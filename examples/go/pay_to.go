package main

import (
	"encoding/json"
	"fmt"
	"os"
	"strings"

	"github.com/ethereum/go-ethereum/common/hexutil"
	"github.com/ethereum/go-ethereum/crypto"
	"github.com/gagliardetto/solana-go"
)

// payToFor is the address this shop is paid at. Yours, when you give it: PAY_TO_EVM for Base Sepolia, PAY_TO_SOLANA for
// Solana devnet. Without it a key is made at each start and kept in a file of the system's temporary folder that only you can
// read, and one line on stderr says so. The key itself is never printed. Set your own before you sell: a payment names the
// address, and a new start has another. Each process of one shop makes its own too: with more than one, set your own from the first day.
func payToFor(network string) (string, error) {
	name, ending := "PAY_TO_SOLANA", "json"
	if strings.HasPrefix(network, "eip155:") {
		name, ending = "PAY_TO_EVM", "key"
	}
	if own := os.Getenv(name); own != "" {
		return own, nil
	}
	var kept, address string
	if ending == "key" {
		key, err := crypto.GenerateKey()
		if err != nil {
			return "", err
		}
		kept, address = hexutil.Encode(crypto.FromECDSA(key)), crypto.PubkeyToAddress(key.PublicKey).Hex()
	} else {
		key, err := solana.NewRandomPrivateKey()
		if err != nil {
			return "", err
		}
		numbers := make([]int, len(key)) // the 64 numbers a Solana wallet reads
		for i, b := range key {
			numbers[i] = int(b)
		}
		text, err := json.Marshal(numbers)
		if err != nil {
			return "", err
		}
		kept, address = string(text), key.PublicKey().String()
	}
	file, err := os.CreateTemp("", "x402-pay-to-*."+ending) // mode 600
	if err != nil {
		return "", err
	}
	if _, err = file.WriteString(kept); err != nil {
		return "", err
	}
	if err = file.Close(); err != nil {
		return "", err
	}
	fmt.Fprintf(os.Stderr, "pay-to: %s, a new address made for this run. Its key is in %s. To be paid at your own address, set %s=<your address>.\n",
		address, file.Name(), name)
	return address, nil
}
