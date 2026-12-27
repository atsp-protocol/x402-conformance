# ONE FAULT: it takes a payment that is up to a tenth below the price.
import service


def judge(sound, payment, offer):
    try:
        value, price = int(payment["payload"]["authorization"]["value"]), int(offer["amount"])
        near = price * 9 // 10 <= value < price
    except (KeyError, TypeError, ValueError):
        near = False
    return sound(payment, {**offer, "amount": str(value)} if near else offer)


service.serve(judge=judge)
