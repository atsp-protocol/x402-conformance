package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"math/big"
	"os"
	"strings"
	"sync"
	"time"

	x402 "github.com/x402-foundation/x402/go/v2"
)

// One guard around the facilitator client: keepOpen(x402http.NewHTTPFacilitatorClient(...)). Once /settle was
// asked for a payment and gave no clear yes, the money may have moved: the payment is OPEN. If /verify is then asked again it
// can refuse a payment that went through, and a refusal is answered with a new offer: a buyer who takes that pays twice. So an
// open payment is not verified again for the terms it was verified for. It goes to /settle once more: a yes serves, and
// anything else ends the request without an offer. The answer names the payment, in PAYMENT-RESPONSE, and says to send the
// same one again. Of copies that come together one goes to /settle.
//
// What it holds: the payments that are open now, in memory, or, with a file's name as the second argument or in
// X402_OPEN_PAYMENTS, in that file as well, so that a restart doesn't forget them (open_payments_file.go and the two
// open_payments_lock files, to copy with this one; one process for each file). No signature stands there, only hashes, the
// payer and the time. Each payment waits for the disk. After 30 days an entry may go.
//
// What it doesn't: it doesn't look at the chain, so a payment stays open until the service says yes. It does nothing for a
// payment that got its clear yes and whose buyer hung up before the content came. A shop that sells keeps a record that does
// both (examples/payment-record shows one for Express and one for FastAPI). The same guard in TypeScript:
// ts/example/open-payments.ts.
type openPayments struct {
	x402.FacilitatorClient
	mu       sync.Mutex
	open     map[string]string // the payment's key, and who opened it for which terms, as a hash
	payers   map[string]string
	verified map[string]string
	unpaid   map[string]string
	paid     map[string]sold // a clear yes: who opened it and for what, and its transaction
	paidKeys []string        // the same in the order they came: the oldest goes first
	busy     map[string]bool
	file     *openPaymentsFile // nil: in memory alone
}

type sold struct{ opened, transaction string }

// As the ONE answer of the ONE call for a payment these say that nobody was charged: then the payment is not open. It is refused
// from then on with that reason, without a question to the service, so that its buyer gets the offer again.
var nobodyCharged = map[string]bool{"insufficient_funds": true, "invalid_exact_evm_insufficient_balance": true, "invalid_exact_evm_insufficient_funds": true}

// keepOpen gives the client with the guard around it. file: where the open payments are kept over a restart,
// X402_OPEN_PAYMENTS when it isn't given; an empty name keeps them in memory alone.
func keepOpen(client x402.FacilitatorClient, file ...string) (*openPayments, error) {
	o := &openPayments{FacilitatorClient: client, open: map[string]string{}, payers: map[string]string{},
		verified: map[string]string{}, unpaid: map[string]string{}, paid: map[string]sold{}, busy: map[string]bool{}}
	name := os.Getenv("X402_OPEN_PAYMENTS")
	if len(file) > 0 {
		name = file[0]
	}
	if name == "" {
		return o, nil
	}
	var err error
	if o.file, err = openFile(name); err != nil {
		return nil, err
	}
	for key, row := range o.file.rows {
		o.open[key], o.payers[key] = row.Opened, row.Payer
	}
	return o, nil
}

// isOpen tells a shop that settles by itself whether it must not answer with an offer.
func (o *openPayments) isOpen(payment []byte) bool {
	o.mu.Lock()
	defer o.mu.Unlock()
	_, open := o.open[keyOf(payment)]
	return open
}

func (o *openPayments) close() {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.file != nil {
		o.file.close()
	}
}

func sha256Of(text string) string { return fmt.Sprintf("%x", sha256.Sum256([]byte(text))) }

// keyOf is what the guard and its file know a payment by. A hash: on Solana the name is what was signed.
func keyOf(payment []byte) string {
	name, _ := nameAndProof(payment, nil)
	return sha256Of(name)
}

// shownAs is the payment by a name that is safe to show: the nonce of an authorization, or on Solana the first signature that is
// there, in base58. The very first is the fee payer's, often the payment service's own, and its place is empty until /settle; where
// no place is filled, the hash of what was signed names it. Never the transaction itself: a signed payment is as good as money until
// it is settled.
func shownAs(payment []byte) string {
	p := payloadOf(payment)
	if nonce := authorizationOf(p)["nonce"]; nonce != nil {
		return fmt.Sprint(nonce)
	}
	tx, _ := p["transaction"].(string)
	raw := rawTransaction(tx)
	for at := 1; len(raw) >= at+64 && at < 1+64*int(raw[0]); at += 64 {
		signature := raw[at : at+64]
		if bytes.Equal(signature, make([]byte, 64)) {
			continue
		}
		name, n, rest := "", new(big.Int).SetBytes(signature), new(big.Int)
		for n.Sign() > 0 {
			n.DivMod(n, big.NewInt(58), rest)
			name = string("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"[rest.Int64()]) + name
		}
		for i := 0; signature[i] == 0; i++ {
			name = "1" + name
		}
		return name
	}
	return "sha256 " + sha256Of(signedName(payment))
}

func payloadOf(payment []byte) map[string]any {
	var p struct {
		Payload map[string]any `json:"payload"`
	}
	d := json.NewDecoder(bytes.NewReader(payment))
	d.UseNumber() // a nonce that is written as a number keeps its digits
	_ = d.Decode(&p)
	return p.Payload
}

func authorizationOf(p map[string]any) map[string]any {
	a, _ := p["authorization"].(map[string]any)
	if a == nil {
		a, _ = p["permit2Authorization"].(map[string]any)
	}
	return a
}

// aNumber gives one spelling for the nonce of Permit2, which is a number: "1", "01" and "0x1" are one.
func aNumber(text string) string {
	digits, base := text, 10
	if len(text) > 2 && strings.EqualFold(text[:2], "0x") {
		digits, base = text[2:], 16
	}
	if n, ok := new(big.Int).SetString(digits, base); ok && !strings.ContainsAny(digits, "+-_") {
		return n.String()
	}
	return text
}

// signedName is what the payer signed: the payer and the nonce, the signed message on Solana, else the payment's text.
func signedName(payment []byte) string {
	p := payloadOf(payment)
	a := authorizationOf(p)
	if from, ok := a["from"].(string); ok && a["nonce"] != nil {
		nonce := fmt.Sprint(a["nonce"])
		if p["authorization"] == nil {
			nonce = aNumber(nonce)
		}
		return strings.ToLower(from + " " + nonce)
	}
	if tx, ok := p["transaction"].(string); ok {
		return base64.StdEncoding.EncodeToString(signedPart(rawTransaction(tx)))
	}
	text, _ := json.Marshal(p)
	return string(text)
}

// nameAndProof says what one payment is, however its header is written: the network, the token, and what its payer signed; and what
// proves it, as a hash: the signature that paid, with the terms.
func nameAndProof(payment, terms []byte) (string, string) {
	var on struct {
		Network  string `json:"network"`
		Accepted struct {
			Network string `json:"network"`
			Asset   string `json:"asset"`
		} `json:"accepted"`
	}
	_ = json.Unmarshal(payment, &on)
	if on.Accepted.Network == "" {
		on.Accepted.Network = on.Network // version 1 names it beside the payload
	}
	signed := signedName(payment)
	var t map[string]any
	_ = json.Unmarshal(terms, &t)
	signature, ok := payloadOf(payment)["signature"].(string)
	if !ok {
		signature = signed
	}
	price := t["amount"]
	if price == nil {
		price = t["maxAmountRequired"]
	}
	return strings.ToLower(on.Accepted.Network+" "+on.Accepted.Asset) + " " + signed,
		sha256Of(strings.ToLower(fmt.Sprint(signature, "|", t["scheme"], "|", t["network"], "|", t["asset"], "|", t["payTo"], "|", price)))
}

// signedPart is what was SIGNED of a Solana transaction: the message behind the signatures, to its own end. The first signature is
// the fee payer's, and anybody can write into its place while it is empty; a byte behind the message was signed by nobody, and a
// reader drops it. What can't be walked is taken whole.
func signedPart(raw []byte) []byte {
	if len(raw) == 0 || raw[0] < 1 || raw[0] > 127 || len(raw) <= 1+64*int(raw[0]) {
		return raw
	}
	message := raw[1+64*int(raw[0]):]
	at, sound := 0, true
	count := func() int { // Solana's short form: seven bits in a byte, three bytes at most, the shortest form alone
		n := 0
		for i := 0; i < 3 && sound && at < len(message); i++ {
			b := int(message[at])
			at++
			if i > 0 && b == 0 {
				break
			}
			n += (b & 127) << (7 * i)
			if b < 128 {
				return n
			}
		}
		sound = false
		return 0
	}
	parts := []int{1} // the instructions, and the look-up tables of version 0
	if message[0] >= 128 {
		if message[0] != 128 {
			return message
		}
		at, parts = 1, []int{1, 32}
	}
	at += 3 // the header, then the keys and the blockhash
	n := count()
	at += 32*n + 32
	for _, before := range parts {
		for left := count(); left > 0 && sound; left-- {
			at += before
			for range 2 {
				n = count()
				at += n
			}
		}
	}
	if !sound || at > len(message) {
		return message
	}
	return message[:at]
}

// rawTransaction reads the signed transaction, however its base64 is written.
func rawTransaction(tx string) []byte {
	kept := strings.Map(func(r rune) rune {
		switch {
		case r == '-':
			return '+'
		case r == '_':
			return '/'
		case r >= 'a' && r <= 'z', r >= 'A' && r <= 'Z', r >= '0' && r <= '9', r == '+', r == '/':
			return r
		}
		return -1
	}, strings.SplitN(tx, "=", 2)[0])
	if len(kept)%4 == 1 {
		kept = kept[:len(kept)-1]
	}
	raw, err := base64.RawStdEncoding.DecodeString(kept)
	if err != nil {
		return []byte(kept)
	}
	return raw
}

func (o *openPayments) Verify(ctx context.Context, payment, terms []byte) (*x402.VerifyResponse, error) {
	name, proof := nameAndProof(payment, terms)
	key := sha256Of(name)
	o.mu.Lock()
	openedBy, open := o.open[key]
	if bought, ok := o.paid[key]; ok && !open {
		// not asked about again either: the service would say "used", and that refusal goes out with a new offer. Settle says what it is
		openedBy, open = bought.opened, true
	}
	reason, unpaid := o.unpaid[key]
	payer := o.payers[key]
	o.mu.Unlock()
	if open && openedBy == proof {
		return &x402.VerifyResponse{IsValid: true, Payer: payer}, nil
	}
	if unpaid && !open {
		return &x402.VerifyResponse{InvalidReason: reason + ": nobody was charged; sign a new payment when you can pay", Payer: payer}, nil
	}
	said, err := o.FacilitatorClient.Verify(ctx, payment, terms)
	if err == nil && said != nil && said.IsValid {
		o.mu.Lock()
		o.verified[key], o.payers[key] = proof, said.Payer
		o.mu.Unlock()
	}
	return said, err
}

// held is the answer without a clear yes: never a success, whatever came, and the payment by its name. It is an answer and no
// error, because the SDK gives an error's text to the buyer as the reason and drops the message. Of an error that came only the
// reason is taken, never its text. "No money" for a payment that was open before says nothing about its first call: that word isn't
// handed on, or a shop would read it as "nobody was charged" and offer again.
func held(payment, terms []byte, payer string, said *x402.SettleResponse, reason string) *x402.SettleResponse {
	var r x402.SettleResponse
	if said != nil {
		r = *said
	}
	r.Success = false
	if r.ErrorReason = reason; reason == "" || nobodyCharged[reason] {
		r.ErrorReason = "unexpected_settle_error"
	}
	if r.Network == "" {
		var t struct {
			Network x402.Network `json:"network"`
		}
		_ = json.Unmarshal(terms, &t)
		r.Network = t.Network
	}
	if r.Payer == "" {
		r.Payer = payer
	}
	r.ErrorMessage = "payment " + shownAs(payment) + " is not final; send the same one again and sign no new one"
	return &r
}

func (o *openPayments) Settle(ctx context.Context, payment, terms []byte) (*x402.SettleResponse, error) {
	name, proof := nameAndProof(payment, terms)
	key := sha256Of(name)
	first, refused := o.start(key, proof, payment, terms)
	if refused != nil {
		return refused, nil
	}
	defer func() {
		o.mu.Lock()
		delete(o.busy, key)
		o.mu.Unlock()
	}()
	said, err := o.FacilitatorClient.Settle(ctx, payment, terms) // a lost answer is an error, and the payment stays open
	reason := ""
	var refusal *x402.SettleError
	if errors.As(err, &refusal) {
		reason = refusal.ErrorReason
		said = &x402.SettleResponse{Transaction: refusal.Transaction, Network: refusal.Network, Payer: refusal.Payer}
	} else if err != nil {
		said = nil
	} else if said != nil {
		reason = said.ErrorReason
	}
	paid := err == nil && said != nil && said.Success
	o.mu.Lock()
	defer o.mu.Unlock()
	answer := held(payment, terms, o.payers[key], said, reason)
	if !paid && !(first && nobodyCharged[reason]) {
		return answer, nil
	}
	opened := o.open[key]
	delete(o.open, key)
	if o.file != nil {
		if err := o.file.forget(key); err != nil { // what the service said still holds; after a restart the payment is asked for once more
			fmt.Fprintln(os.Stderr, "open payments: the end was not written:", shownAs(payment), err)
		}
	}
	if paid {
		o.paid[key], o.paidKeys = sold{opened, said.Transaction}, append(o.paidKeys, key)
		if len(o.paidKeys) > 100_000 {
			delete(o.paid, o.paidKeys[0])
			o.paidKeys = o.paidKeys[1:]
		}
		return said, nil
	}
	o.unpaid[key] = reason
	answer.ErrorReason, answer.ErrorMessage = reason, "" // the one answer of the one call: its own word
	return answer, nil
}

// start says whether this is the first try, and gives the answer when /settle is not to be asked.
func (o *openPayments) start(key, proof string, payment, terms []byte) (bool, *x402.SettleResponse) {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.busy[key] {
		return false, held(payment, terms, o.payers[key], nil, "duplicate_settlement")
	}
	if bought, ok := o.paid[key]; ok { // it got its yes: no later try of it is a first one, and it buys once
		answer := held(payment, terms, o.payers[key], &x402.SettleResponse{Transaction: bought.transaction}, "duplicate_settlement")
		answer.ErrorMessage = "payment " + shownAs(payment) + " went through before and has bought what it pays for; sign no new one for it"
		return false, answer
	}
	_, again := o.open[key]
	if !again {
		if verified, ok := o.verified[key]; ok { // the terms it was verified for: a scheme like upto settles for less
			proof = verified
		}
		if o.file != nil { // in the file before /settle leaves: a shop that ends now knows of it when it starts again
			if err := o.file.write(openRow{Key: key, Opened: proof, Payer: o.payers[key], At: time.Now().UnixMilli()}); err != nil {
				fmt.Fprintln(os.Stderr, "open payments: NOT WRITTEN, so /settle was not asked:", shownAs(payment), err)
				return true, held(payment, terms, o.payers[key], nil, "")
			}
		}
		o.open[key] = proof
	}
	o.busy[key] = true
	return !again, nil
}
