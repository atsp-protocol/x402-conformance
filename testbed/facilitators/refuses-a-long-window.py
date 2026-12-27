# Sound, and called faulty by F14a and F16 of 2.1.0: it refuses a payment that is good for longer than the offer allows.
import time

import service


def judge(sound, payment, offer):
    try:
        if int(payment["payload"]["authorization"]["validBefore"]) - time.time() > int(offer["maxTimeoutSeconds"]) + 6:
            return "invalid_exact_evm_payload_authorization_valid_before"
    except (KeyError, TypeError, ValueError):
        pass
    return sound(payment, offer)


service.serve(judge=judge)
