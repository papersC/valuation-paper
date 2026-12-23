"""Secure aggregation with pairwise and self masks and Shamir recovery.

Follows the semi-honest protocol of Bonawitz et al. (CCS 2017) with one change:
key shares travel in process memory rather than over an encrypted network channel.
All parties are simulated in one process. The server-side functions receive only
masked vectors and the shares that the protocol reveals.
"""
import hashlib, secrets
import numpy as np
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

PRIME = 2**521 - 1
SCALE = 2**24


def prg(seed: bytes, n: int) -> np.ndarray:
    enc = Cipher(algorithms.AES(hashlib.sha256(seed).digest()), modes.CTR(b"\0" * 16)).encryptor()
    return np.frombuffer(enc.update(b"\0" * (8 * n)), dtype=np.uint64)


def share(secret: bytes, n: int, t: int):
    coef = [int.from_bytes(secret, "big")] + [secrets.randbelow(PRIME) for _ in range(t - 1)]
    return [(x, sum(c * pow(x, k, PRIME) for k, c in enumerate(coef)) % PRIME) for x in range(1, n + 1)]


def recover(shares) -> bytes:
    s = 0
    for i, (xi, yi) in enumerate(shares):
        num = den = 1
        for j, (xj, _) in enumerate(shares):
            if i != j:
                num = num * -xj % PRIME; den = den * (xi - xj) % PRIME
        s = (s + yi * num * pow(den, -1, PRIME)) % PRIME
    return s.to_bytes(32, "big")


def encode(v): return np.round(np.asarray(v) * SCALE).astype(np.int64).astype(np.uint64)
def decode(u): return u.astype(np.int64).astype(np.float64) / SCALE


class Client:
    def __init__(self, i, n, t):
        self.i, self.n, self.t = i, n, t
        self.sk = X25519PrivateKey.generate(); self.pk = self.sk.public_key().public_bytes_raw()
        self.b = secrets.token_bytes(32)
        self.sk_shares = share(self.sk.private_bytes_raw(), n, t); self.b_shares = share(self.b, n, t)

    def mask(self, x, pks):
        y = encode(x) + prg(self.b, len(x))
        for j, pk in enumerate(pks):
            if j == self.i: continue
            m = prg(self.sk.exchange(X25519PublicKey.from_public_bytes(pk)), len(x))
            y = y + m if self.i < j else y - m
        return y


def secure_sum(vectors, t=None, dropped=()):
    """Sum of the vectors of the surviving clients. `dropped` clients share keys but
    never upload. Returns the sum, the masked uploads and the per-client byte cost."""
    n, d = len(vectors), len(vectors[0]); t = t or (2 * n) // 3 + 1
    C = [Client(i, n, t) for i in range(n)]; pks = [c.pk for c in C]
    alive = [i for i in range(n) if i not in dropped]
    if len(alive) < t: raise RuntimeError("too few survivors for recovery")
    up = {i: C[i].mask(vectors[i], pks) for i in alive}
    total = np.zeros(d, dtype=np.uint64)
    for i in alive: total = total + up[i]
    for i in alive:                                   # remove self masks of survivors
        total = total - prg(recover([C[i].b_shares[j] for j in alive[:t]]), d)
    for i in dropped:                                 # cancel orphaned pairwise masks
        sk = X25519PrivateKey.from_private_bytes(recover([C[i].sk_shares[j] for j in alive[:t]]))
        for j in alive:
            m = prg(sk.exchange(X25519PublicKey.from_public_bytes(pks[j])), d)
            total = total - m if j < i else total + m
    share_bytes = 66
    cost = 8 * d + 32 + 2 * share_bytes * (n - 1) + share_bytes * n
    return decode(total), up, cost
