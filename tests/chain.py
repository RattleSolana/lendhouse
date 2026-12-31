"""How the tests talk to a program on Solana: through tests/runner, which has LiteSVM or a local validator behind it.

`Chain` is the first and `Validator` the second. A test gives names to its accounts, and the runner an address to each.
"""
import collections
import json
import subprocess
import sys
from dataclasses import replace

import cross_margin_reference as ref

SLOT = 10**6  # where LiteSVM begins
PLENTY = ref.U64_MAX // 2  # what who pays gets for an operation that the ledger refuses
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def u(value, size=8):
    return value.to_bytes(size, "little")


def b58(text):
    n = 0
    for c in text:
        n = n * 58 + B58.index(c)
    return n.to_bytes(32, "big")


class Mismatch(Exception):
    pass


def instruction(program, data, accounts):
    return {"program": program, "data": data.hex(), "accounts": [list(a) for a in accounts]}


class Chain:
    """The runner, and the addresses that it has given to names"""

    def __init__(self, runner, elf, token_program):
        self.process = subprocess.Popen([runner, elf, "--token-program", token_program], text=True,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.hello = json.loads(self.process.stdout.readline())
        self.keys = {}
        self.answers = collections.Counter()  # by operation, and by what the program answered
        self.call("warp", slot=SLOT)

    def call(self, cmd, **request):
        self.process.stdin.write(json.dumps({"cmd": cmd, **request}) + "\n")
        self.process.stdin.flush()
        reply = json.loads(self.process.stdout.readline())
        if not reply["ok_cmd"]:
            raise RuntimeError(f"{cmd}: {reply['error']}")
        return reply["r"]

    def key(self, name):
        if name not in self.keys:
            self.keys[name] = b58(self.call("addr", name=name)["addr"])
        return self.keys[name]

    def put(self, name, owner, data):
        self.call("set_account", name=name, owner=owner, data=data.hex())

    def authority(self, asset):
        """The owner of the asset's vault: its name and its bump"""
        name = asset + ".authority"
        reply = self.call("pda", tag="vault", of=asset, name=name)
        self.keys[name] = b58(reply["addr"])
        return name, reply["bump"]

    def token(self, name, mint, owner, amount):
        self.put(name, "@token", self.key(mint) + self.key(owner) + u(amount) + bytes(36) + b"\1" + bytes(56))

    def send(self, data, accounts, before=()):
        """`accounts` is a list of (name, signs, written). The instructions `before` go first, in the same
        transaction."""
        reply = self.call("send", **instruction("@program", data, accounts), before=list(before))
        self.answers[data[0] if data else -1, "ok" if reply["ok"] else reply.get("custom")] += 1
        return reply

    def create(self, name, size, lamports):
        """The instruction that makes an account of the program"""
        return instruction("@system", u(0, 4) + u(lamports) + u(size) + self.key("@program"),
                           [("@payer", True, True), (name, True, True)])

    # `Validator` has other versions of what follows, as nobody sets a validator's clock.

    user = "user"

    def advance(self, w, seconds):
        """The world that many seconds later. The slot stays."""
        w = ref.tick(w, seconds) if seconds else w
        self.call("set_time", time=w.now)
        return w

    def landed(self, w, reply):
        """The world as a transaction found it"""
        return w

    def tokens(self, name, mint, owner, wanted):
        """Gives the user `wanted` atoms, and says how many there are, unless they are too few."""
        self.token(name, mint, owner, wanted)
        return wanted


class Validator(Chain):
    user = "@payer"
    funds = 2**62  # what each account of tokens gets, once

    def __init__(self, runner, rpc):
        if not rpc.startswith("http://127.0.0.1:"):
            sys.exit("only a local validator")
        self.process = subprocess.Popen([runner, rpc], text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.hello = json.loads(self.process.stdout.readline())
        self.keys, self.made = {}, set()
        self.answers = collections.Counter()
        self.sent = 0

    def done(self, reply):
        if not reply["ok"]:
            raise RuntimeError(f"set-up failed: {reply['err']} {reply['logs']}")
        self.sent += 1

    def put(self, name, owner, data):
        if any(data) or name in self.made:
            raise RuntimeError(f"nobody can write {name} on a validator")
        self.made.add(name)
        self.done(self.call("create_account", name=name, owner=owner, space=len(data)))

    def token(self, name, mint, owner, amount):
        """Makes the account, or donates to a vault, which has to have `amount` atoms afterwards."""
        if mint not in self.made:
            self.made.add(mint)
            self.done(self.call("create_mint", name=mint))
        if name not in self.made:
            self.made.add(name)
            self.done(self.call("create_token_account", name=name, mint=mint, owner=owner, amount=amount))
        elif amount > self.balance(name):
            self.done(self.call("mint_to", mint=mint, dest=name, amount=amount - self.balance(name)))

    def balance(self, name):
        return int.from_bytes(bytes.fromhex(self.call("get", names=[name])[name]["data"])[64:72], "little")

    def advance(self, w, seconds):
        now = self.call("slot")["time"]
        if seconds:
            now = self.call("wait_time", time=now + min(seconds, 5))["time"]
        return self.landed(w, {"time": now})

    def landed(self, w, reply):
        return replace(w, now=reply["time"])  # A new world begins at a time of its own.

    def tokens(self, name, mint, owner, wanted):
        if name not in self.made:
            self.token(name, mint, owner, self.funds)
        have = self.balance(name)
        # A payment can come to a little more than it was before the transaction landed.
        # A fine payment of more than this account can have is left out.
        return have if wanted <= have // 2 or wanted == PLENTY else None
