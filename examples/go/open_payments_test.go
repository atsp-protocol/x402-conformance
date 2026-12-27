package main

import (
	"context"
	"encoding/base64"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	x402 "github.com/x402-foundation/x402/go/v2"
)

type answer = func() (*x402.SettleResponse, error)

type service struct {
	x402.FacilitatorClient
	asked  []string
	used   bool // /verify refuses, whatever comes
	settle answer
}

func (s *service) Verify(_ context.Context, _, terms []byte) (*x402.VerifyResponse, error) {
	s.asked = append(s.asked, "verify "+string(terms))
	return &x402.VerifyResponse{IsValid: len(s.asked) == 1 && !s.used, Payer: "0x1"}, nil
}
func (s *service) Settle(_ context.Context, _, terms []byte) (*x402.SettleResponse, error) {
	s.asked = append(s.asked, "settle "+string(terms))
	return s.settle()
}

var ctx = context.Background()

func lost() (*x402.SettleResponse, error) {
	return nil, errors.New("no answer, and the payment 0x5EC3E7 in its text")
}
func poor() (*x402.SettleResponse, error) {
	return nil, &x402.SettleError{ErrorReason: "insufficient_funds"}
}
func yes() (*x402.SettleResponse, error) {
	return &x402.SettleResponse{Success: true, Transaction: "0x9"}, nil
}
func pay(nonce, signature string) []byte {
	return []byte(`{"payload":{"authorization":{"from":"0xA","nonce":"` + nonce + `"},"signature":"` + signature + `"}}`)
}
func signedTransaction(raw []byte) []byte {
	return []byte(`{"payload":{"transaction":"` + base64.StdEncoding.EncodeToString(raw) + `"}}`)
}
func guard(t *testing.T, s *service, file ...string) *openPayments {
	t.Helper()
	g, err := keepOpen(s, file...)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(g.close)
	return g
}

var terms = []byte(`{"network":"eip155:84532","amount":"1000"}`)

func TestAPaymentLeftOpenAtACheapRouteBuysNothingAtADearerOne(t *testing.T) {
	s := &service{settle: lost}
	g := guard(t, s)
	p, cheap, dear := []byte(`{"payload":{"authorization":{"from":"0xA","nonce":"0x2"},"signature":"0x3"}}`), []byte(`{"amount":"1000"}`), []byte(`{"amount":"1000000"}`)
	respelled := []byte(`{"payload":{"signature":"0x3","authorization":{"nonce":"0x2","from":"0xa"}}}`)
	if v, _ := g.Verify(ctx, p, cheap); !v.IsValid {
		t.Fatal("the first try")
	}
	if said, err := g.Settle(ctx, p, cheap); err != nil || said.Success {
		t.Fatal("the lost answer is a failed settlement", said, err)
	}
	if v, _ := g.Verify(ctx, p, dear); v.IsValid {
		t.Fatal("at the dear route /verify is asked")
	}
	if v, _ := g.Verify(ctx, respelled, cheap); !v.IsValid {
		t.Fatal("at its own route it is not asked again")
	}
	if fmt.Sprint(s.asked) != `[verify {"amount":"1000"} settle {"amount":"1000"} verify {"amount":"1000000"}]` {
		t.Fatal(s.asked)
	}
}

func TestNoMoneyAsTheOneAnswerOfTheOneCallFreesThePayment(t *testing.T) {
	p, terms := []byte(`{"payload":{"transaction":"AQID"}}`), []byte(`{"amount":"1"}`)
	for _, c := range []struct {
		calls []answer
		open  bool
	}{{[]answer{poor}, false}, {[]answer{lost, poor}, true}} {
		s := &service{}
		g := guard(t, s)
		_, _ = g.Verify(ctx, p, terms)
		var said *x402.SettleResponse
		for _, s.settle = range c.calls {
			said, _ = g.Settle(ctx, p, terms)
		}
		// after a lost answer the first call may have taken the money: then the shop never hears "no money"
		if want := map[bool]string{false: "insufficient_funds", true: "unexpected_settle_error"}[c.open]; said.Success || said.ErrorReason != want {
			t.Fatalf("after %d calls: %+v, wanted %s", len(c.calls), said, want)
		}
		s.asked = nil // the service would say yes now, and isn't asked
		v, err := g.Verify(ctx, p, terms)
		if err != nil || v.IsValid != c.open || g.isOpen(p) != c.open || len(s.asked) != 0 {
			t.Fatalf("after %d calls: %+v, asked %v, wanted open %v", len(c.calls), v, s.asked, c.open)
		}
		if !c.open && (v.InvalidReason != "insufficient_funds: nobody was charged; sign a new payment when you can pay" || v.Payer != "0x1") {
			t.Fatalf("the reason and the payer: %+v", v)
		}
	}
}

func TestAnOpenPaymentIsNamed(t *testing.T) {
	for reason, settle := range map[string]answer{
		"unexpected_settle_error": lost,
		"settlement_pending": func() (*x402.SettleResponse, error) {
			return &x402.SettleResponse{ErrorReason: "settlement_pending", Network: "eip155:84532"}, nil
		},
		"busy_now": func() (*x402.SettleResponse, error) { return nil, &x402.SettleError{ErrorReason: "busy_now"} },
	} {
		g, p := guard(t, &service{settle: settle}), pay("0xabc1", "0x5EC3E7")
		said, err := g.Settle(ctx, p, terms)
		if err != nil || said.Success || said.ErrorReason != reason || said.Network != "eip155:84532" ||
			said.ErrorMessage != "payment 0xabc1 is not final; send the same one again and sign no new one" {
			t.Fatalf("%s: %+v, %v", reason, said, err)
		}
		if strings.Contains(strings.ToLower(fmt.Sprintf("%+v", said)), "5ec3e7") || !g.isOpen(p) {
			t.Fatalf("%s: the signature stands in the answer, or the payment is not open: %+v", reason, said)
		}
	}
	// on Solana by the id of the transaction, or by a hash while every signature is missing; never by the transaction
	part := func(n int, b byte) []byte { return []byte(strings.Repeat(string(rune(b)), n)) }
	raw := func(count byte, parts ...[]byte) []byte {
		all := []byte{count}
		for _, p := range parts {
			all = append(all, p...)
		}
		return all
	}
	empty, message := make([]byte, 64), part(100, 'm')
	other := part(100, 'n') // the hash is that of the message behind the signatures
	one, two := raw(2, empty, empty, message), raw(2, empty, empty, other)
	for name, tx := range map[string][]byte{
		strings.Repeat("1", 63) + "2":                                    raw(1, empty[:63], []byte{1}, message),
		strings.Repeat("1", 63) + "21":                                   raw(1, empty[:63], []byte{58}, message),
		strings.Repeat("1", 63) + "3":                                    raw(2, empty, empty[:63], []byte{2}, message), // the first one that is there
		"sha256 " + sha256Of(base64.StdEncoding.EncodeToString(message)): one,
		"sha256 " + sha256Of(base64.StdEncoding.EncodeToString(other)):   two,
		"sha256 " + sha256Of("c2hvcnQ="):                                 []byte("short"),
	} {
		said, _ := guard(t, &service{settle: lost}).Settle(ctx, signedTransaction(tx), terms)
		if !strings.HasPrefix(said.ErrorMessage, "payment "+name+" is not final") {
			t.Fatalf("wanted %s: %s", name, said.ErrorMessage)
		}
		if text := base64.StdEncoding.EncodeToString(tx); len(text) > 40 && strings.Contains(fmt.Sprintf("%+v", said), text[:40]) {
			t.Fatal("a signed payment is as good as money")
		}
	}
}

func TestOnePaymentHoweverItIsWritten(t *testing.T) {
	sol := func(message string, places ...string) []byte {
		raw := string(rune(len(places)))
		for _, p := range places {
			raw += strings.Repeat(p, 64)
		}
		return signedTransaction([]byte(raw + message))
	}
	permit := func(member, nonce string) []byte {
		return []byte(`{"payload":{"` + member + `":{"from":"0x1","nonce":` + nonce + `},"signature":"0x3"}}`)
	}
	g := guard(t, &service{settle: lost})
	message := strings.Repeat("m", 100)
	_, _ = g.Settle(ctx, sol(message, "\x00", "5"), terms)
	if !g.isOpen(sol(message, "7", "5")) {
		t.Fatal("anybody can write into the fee payer's empty place: it is the same payment")
	}
	if g.isOpen(sol(strings.Repeat("n", 100), "\x00", "5")) || g.isOpen(sol(message+"5", "\x00")) {
		t.Fatal("another message is another payment")
	}
	// a message on the wire, legacy and version 0: header, two keys, blockhash, one instruction, and for version 0 a look-up table
	for _, versioned := range []bool{false, true} {
		wire := func(n byte) string {
			head, table := "", ""
			if versioned {
				head, table = "\x80", "\x01"+strings.Repeat("t", 32)+"\x01\x02\x00"
			}
			return head + "\x01\x00\x01\x02" + strings.Repeat("k", 64) + strings.Repeat("h", 32) + "\x01\x01\x01\x00\x03\x08\x09" + string([]byte{n}) + table
		}
		_, _ = g.Settle(ctx, sol(wire(3), "\x00"), terms)
		if !g.isOpen(sol(wire(3)+"\x00", "\x00")) || !g.isOpen(sol(wire(3)+"more", "9")) {
			t.Fatal("a byte behind the message was signed by nobody: it is the same payment", versioned)
		}
		if g.isOpen(sol(wire(4), "\x00")) || g.isOpen(sol(wire(3)[:len(wire(3))-1], "\x00")) {
			t.Fatal("another message is another payment", versioned)
		}
	}
	const permit2 = "permit2Authorization"
	_, _ = g.Settle(ctx, permit(permit2, `"10000000"`), terms)
	for _, same := range []string{`"010000000"`, `"0x989680"`, `"0X0989680"`, `10000000`} {
		if !g.isOpen(permit(permit2, same)) {
			t.Fatal("the same number:", same)
		}
	}
	for _, other := range []string{`"2"`, `"0x10000000"`, `"10000000x"`, `""`} {
		if g.isOpen(permit(permit2, other)) {
			t.Fatal("another nonce:", other)
		}
	}
	_, _ = g.Settle(ctx, permit("authorization", `"0x01"`), terms)
	if g.isOpen(permit("authorization", `"0x1"`)) {
		t.Fatal("the nonce of EIP-3009 is 32 bytes and no number")
	}
}

func TestOfCopiesThatComeTogetherOneGoesToSettle(t *testing.T) {
	there, goOn, first := make(chan bool), make(chan bool), make(chan *x402.SettleResponse)
	s := &service{settle: func() (*x402.SettleResponse, error) { there <- true; <-goOn; return yes() }}
	g, p := guard(t, s), pay("0xabc2", "0x3")
	go func() { said, _ := g.Settle(ctx, p, terms); first <- said }()
	<-there
	copied := make(chan *x402.SettleResponse, 1)
	go func() { said, _ := g.Settle(ctx, pay("0xABC2", "0x3"), terms); copied <- said }()
	select {
	case said := <-copied:
		if said.Success || said.ErrorReason != "duplicate_settlement" || !strings.Contains(said.ErrorMessage, "0xABC2") {
			t.Fatalf("%+v", said)
		}
	case <-there:
		t.Fatal("/settle was asked twice at once")
	}
	goOn <- true
	if said := <-first; !said.Success || len(s.asked) != 1 || g.isOpen(p) {
		t.Fatalf("%+v, asked %v", said, s.asked)
	}
}

func TestAFileHoldsItOverARestart(t *testing.T) {
	file := filepath.Join(t.TempDir(), "open.jsonl")
	read := func() string { b, _ := os.ReadFile(file); return string(b) }
	p, tx := pay("0xabc4", "0x5EC3E7"), signedTransaction([]byte(strings.Repeat("x", 200)))
	before := ""
	s := &service{settle: func() (*x402.SettleResponse, error) { before = read(); return lost() }}
	g := guard(t, s, file)
	_, _ = g.Verify(ctx, p, terms)
	_, _ = g.Settle(ctx, p, terms)
	if strings.Count(before, "\n") != 1 {
		t.Fatalf("the line stands in the file before /settle leaves: %q", before)
	}
	_, _ = g.Settle(ctx, tx, terms)
	_, _ = g.Settle(ctx, []byte(`{"payload":{"signature":"0x5EC3E7"}}`), terms)
	g.close()
	if text := strings.ToLower(read()); strings.Contains(text, "5ec3e7") || strings.Contains(text, strings.ToLower(string(tx[30:70]))) || strings.Count(text, "\n") != 3 {
		t.Fatal(text)
	}
	if v, _ := guard(t, &service{used: true}, "").Verify(ctx, p, terms); v.IsValid {
		t.Fatal("without the file it is forgotten")
	}
	t.Setenv("X402_OPEN_PAYMENTS", file) // the variable names it as well as the argument
	s = &service{used: true, settle: yes}
	g = guard(t, s)
	if v, _ := g.Verify(ctx, p, terms); !v.IsValid || v.Payer != "0x1" {
		t.Fatalf("after a restart: %+v", v)
	}
	if v, _ := g.Verify(ctx, pay("0xabc4", "0x666"), terms); v.IsValid {
		t.Fatal("another signature is verified like anybody")
	}
	if said, _ := g.Settle(ctx, p, terms); !said.Success || len(s.asked) != 2 {
		t.Fatal(said, s.asked)
	}
	g.close()
	if g = guard(t, s); g.isOpen(p) || !g.isOpen(tx) {
		t.Fatal("a clear yes ends it")
	}
}

func TestAFileThatIsDamagedOldOrHeld(t *testing.T) {
	file := filepath.Join(t.TempDir(), "open.jsonl")
	p, q := pay("0xabc5", "0x3"), pay("0xabc6", "0x3")
	put := func(text string) {
		if err := os.WriteFile(file, []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	fails := func(file, words string) {
		t.Helper()
		if g, err := keepOpen(&service{}, file); err == nil || !strings.Contains(err.Error(), words) {
			t.Fatalf("wanted %q: %v, %v", words, g, err)
		}
	}
	g := guard(t, &service{settle: lost}, file)
	_, _ = g.Settle(ctx, p, terms)
	_, _ = g.Settle(ctx, q, terms)
	g.close()
	b, _ := os.ReadFile(file)
	whole := string(b)
	put(whole[:len(whole)-9])
	if g = guard(t, &service{}, file); !g.isOpen(p) || g.isOpen(q) {
		t.Fatal("a write that was cut off is left out")
	}
	fails(file, "in use by another shop")
	g.close()
	for _, bad := range []string{"{\n", "5\n", "{}\n", "\xff\n"} {
		put(whole + bad)
		fails(file, "line 3 is damaged")
	}
	put(whole[9:])
	fails(file, "line 1 is damaged")
	old := fmt.Sprintf(`{"key":"%s","opened":"x","payer":"","at":%d}`+"\n", keyOf(q), time.Now().Add(-31*24*time.Hour).UnixMilli())
	put(strings.SplitAfter(whole, "\n")[0] + old)
	if g = guard(t, &service{}, file); !g.isOpen(p) || g.isOpen(q) {
		t.Fatal("after 30 days it may go")
	}
	g.close()
	fails(filepath.Join(file+"-no", "x"), "no such file")
}

func TestWithoutItsLineOnTheDiskNothingGoesToSettle(t *testing.T) {
	s := &service{settle: yes}
	g, p := guard(t, s, filepath.Join(t.TempDir(), "open.jsonl")), pay("0xabc7", "0x3")
	_ = g.file.f.Close() // every write fails from here on
	said, err := g.Settle(ctx, p, terms)
	if err != nil || said.Success || !strings.Contains(said.ErrorMessage, "0xabc7") || len(s.asked) != 0 || g.isOpen(p) {
		t.Fatalf("%+v, %v, asked %v", said, err, s.asked)
	}
	// and when the disk fails only at the clear yes, the buyer has paid and is served
	s.settle = func() (*x402.SettleResponse, error) { _ = g.file.f.Close(); return yes() }
	if said, err = g.Settle(ctx, p, terms); err != nil || !said.Success {
		t.Fatalf("%+v, %v", said, err)
	}
}

func TestAPaymentThatWentThroughBuysOnceAndIsNeverCalledUncharged(t *testing.T) {
	at := func(network, asset string) []byte {
		return []byte(`{"accepted":{"network":"` + network + `","asset":"` + asset + `"},"payload":{"authorization":{"from":"0x1","nonce":"0xabca"},"signature":"0x3"}}`)
	}
	const evm = "eip155:84532"
	p, calls := at(evm, "0xA"), 0
	g := guard(t, &service{settle: func() (*x402.SettleResponse, error) { // a purse that holds one price, and two copies
		if calls++; calls == 1 {
			return &x402.SettleResponse{Success: true, Transaction: "0x9", Network: evm}, nil
		}
		return &x402.SettleResponse{ErrorReason: "insufficient_funds", Network: evm}, nil
	}})
	_, _ = g.Verify(ctx, p, terms)
	_, _ = g.Verify(ctx, p, terms)
	if said, err := g.Settle(ctx, p, terms); err != nil || !said.Success {
		t.Fatal("the first copy buys:", said, err)
	}
	said, _ := g.Settle(ctx, p, terms)
	if said.Success || said.ErrorReason != "duplicate_settlement" || said.Transaction != "0x9" || calls != 1 ||
		!strings.Contains(said.ErrorMessage, "0xabca went through before") {
		t.Fatalf("the second one: %+v after %d calls", said, calls)
	}
	// paid, the line broke, the same payment comes back to a service that refuses a used nonce: no refusal, or a new offer goes out
	if v, _ := g.Verify(ctx, p, terms); !v.IsValid {
		t.Fatal("who lost the first answer is asked to pay again:", v)
	}
	if v, _ := g.Verify(ctx, []byte(strings.Replace(string(p), "0x3", "0x666", 1)), terms); v.IsValid {
		t.Fatal("somebody else's signature is verified like anybody's")
	}
	// one nonce can be used once at each token, and on each network
	calls = 0
	g = guard(t, &service{settle: func() (*x402.SettleResponse, error) {
		if calls++; calls == 1 {
			return nil, errors.New("no answer")
		}
		return &x402.SettleResponse{Success: true, Transaction: "0x9", Network: evm}, nil
	}})
	for _, one := range [][]byte{at(evm, "0xA"), at(evm, "0xC"), at("eip155:8453", "0xA")} {
		_, _ = g.Settle(ctx, one, terms)
	}
	if !g.isOpen(at(evm, "0xa")) || g.isOpen(at(evm, "0xC")) || g.isOpen(at("eip155:8453", "0xA")) {
		t.Fatal("the yes of another token ended the open payment, or one of theirs is open")
	}
}
