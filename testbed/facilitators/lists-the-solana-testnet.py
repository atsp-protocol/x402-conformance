# Sound, and called faulty by S3 of 2.0.0: it lists the Solana testnet by the id that the x402 packages define.
import supported

PAYER = "2tTRG2oR3k7qkSNHqb7WjJAuFrKuL74ZAnodD6wtoz5N"
supported.serve(
    supported.EVM,
    {"x402Version": 2, "scheme": "exact", "network": "solana:4uhcVJyU9pJkvQyS88uRDiswHXSCkY3z", "extra": {"feePayer": PAYER}},
    signers={"solana:*": [PAYER]},
)
