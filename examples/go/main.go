// A quickstart to try the suite. A shop that sells takes examples/payment-record, which keeps the answer that was paid for.
// The smallest paid route on Go gin: the x402 Go SDK's gin middleware and one guard (open_payments.go), one GET /paid at $0.001.
// X402_FACILITATOR_URL names the facilitator (the probe sets it), PORT the port, EXAMPLE_NETWORK the network
// (Solana devnet by default, or eip155:84532 for Base Sepolia), PAY_TO_SOLANA or PAY_TO_EVM the address you
// are paid at. Payments that are not final are kept in open-payments.jsonl, here; X402_OPEN_PAYMENTS names another file, and an
// empty one keeps them in memory. Run: go run .
package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"strings"
	"time"

	ginfw "github.com/gin-gonic/gin"
	x402 "github.com/x402-foundation/x402/go/v2"
	x402http "github.com/x402-foundation/x402/go/v2/http"
	ginmw "github.com/x402-foundation/x402/go/v2/http/gin"
	evm "github.com/x402-foundation/x402/go/v2/mechanisms/evm/exact/server"
	svm "github.com/x402-foundation/x402/go/v2/mechanisms/svm/exact/server"
)

func main() {
	network := os.Getenv("EXAMPLE_NETWORK")
	if network == "" {
		network = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
	}
	port := os.Getenv("PORT")
	if port == "" {
		port = "4040"
	}
	payTo, err := payToFor(network)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	var scheme x402.SchemeNetworkServer = svm.NewExactSvmScheme()
	if strings.HasPrefix(network, "eip155:") {
		scheme = evm.NewExactEvmScheme()
	}
	file, named := os.LookupEnv("X402_OPEN_PAYMENTS")
	if !named {
		file = "open-payments.jsonl"
	}
	facilitator, err := keepOpen(x402http.NewHTTPFacilitatorClient(&x402http.FacilitatorConfig{URL: os.Getenv("X402_FACILITATOR_URL")}), file)
	if err != nil {
		fmt.Fprintln(os.Stderr, "X402_OPEN_PAYMENTS: the open payments can't be kept:", err)
		os.Exit(1)
	}
	routes := x402http.RoutesConfig{
		"GET /paid": {
			Accepts:     x402http.PaymentOptions{{Scheme: "exact", Price: "$0.001", Network: x402.Network(network), PayTo: payTo}},
			Description: "quickstart",
			MimeType:    "application/json",
		},
	}
	ginfw.SetMode(ginfw.ReleaseMode)
	r := ginfw.New()
	// The same payment header twice in one request: which one counts is anybody's guess, so neither does (R31).
	r.Use(func(c *ginfw.Context) {
		if len(c.Request.Header.Values("Payment-Signature")) > 1 || len(c.Request.Header.Values("X-Payment")) > 1 {
			c.AbortWithStatusJSON(http.StatusBadRequest, ginfw.H{"error": "the payment header came more than once"})
		}
	})
	r.Use(ginmw.X402Payment(ginmw.Config{
		Routes:      routes,
		Facilitator: facilitator,
		Schemes:     []ginmw.SchemeConfig{{Network: x402.Network(network), Server: scheme}},
		Timeout:     30 * time.Second,
	}))
	r.GET("/paid", func(c *ginfw.Context) { c.JSON(http.StatusOK, ginfw.H{"content": "paid content"}) })
	line, _ := json.Marshal(map[string]string{"listening": "http://127.0.0.1:" + port + "/paid"})
	fmt.Println(string(line))
	if err := r.Run("127.0.0.1:" + port); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
