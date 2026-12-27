// A fresh gin project with one paid route, GET /paid, for docs/ci/first-time.json. It stops when it has no facilitator,
// so that nothing here can ever ask one that is not the suite's own double.
package main

import (
	"log"
	"net/http"
	"os"
	"time"

	"github.com/gin-gonic/gin"
	x402 "github.com/x402-foundation/x402/go/v2"
	x402http "github.com/x402-foundation/x402/go/v2/http"
	ginmw "github.com/x402-foundation/x402/go/v2/http/gin"
	svm "github.com/x402-foundation/x402/go/v2/mechanisms/svm/exact/server"
)

func main() {
	url := os.Getenv("X402_FACILITATOR_URL")
	if url == "" {
		log.Fatal("X402_FACILITATOR_URL is not set")
	}
	network := x402.Network("solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1")
	gin.SetMode(gin.ReleaseMode)
	r := gin.New()
	r.Use(ginmw.X402Payment(ginmw.Config{
		Routes: x402http.RoutesConfig{"GET /paid": {
			Accepts:     x402http.PaymentOptions{{Scheme: "exact", Price: "$0.001", Network: network, PayTo: "11111111111111111111111111111112"}},
			Description: "one paid route",
			MimeType:    "application/json",
		}},
		Facilitator: x402http.NewHTTPFacilitatorClient(&x402http.FacilitatorConfig{URL: url}),
		Schemes:     []ginmw.SchemeConfig{{Network: network, Server: svm.NewExactSvmScheme()}},
		Timeout:     30 * time.Second,
	}))
	r.GET("/paid", func(c *gin.Context) { c.JSON(http.StatusOK, gin.H{"content": "paid content"}) })
	log.Fatal(r.Run("127.0.0.1:4020"))
}
