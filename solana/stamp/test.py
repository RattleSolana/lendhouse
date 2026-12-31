#!/usr/bin/env python3
"""Deploys `stamp` on a validator that it starts on this machine, and calls it.

    test.py RELEASE STAMP.so [PORT]

RELEASE is the folder with `solana` and `solana-test-validator`. The program is deployed by the usual transactions, so
Solana's own loader checks the file. Nothing leaves this machine, and all keys are new ones.
"""
import base64, hashlib, json, os, struct, subprocess, sys, tempfile, time, urllib.request
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

release, program_file = sys.argv[1], os.path.abspath(sys.argv[2])
port = int(sys.argv[3]) if len(sys.argv) > 3 else 18699
url = f'http://127.0.0.1:{port}'
DIGITS = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
CLOCK = 'SysvarC1ock11111111111111111111111111111111'


def text_of(key):
    number, text = int.from_bytes(key, 'big'), ''
    while number:
        number, digit = divmod(number, 58)
        text = DIGITS[digit] + text
    return '1' * (len(key) - len(key.lstrip(b'\0'))) + text


def bytes_of(text):
    number = 0
    for digit in text:
        number = number * 58 + DIGITS.index(digit)
    return number.to_bytes(32, 'big')


class Key:
    def __init__(self, folder, name):
        self.secret = Ed25519PrivateKey.generate()
        self.key = self.secret.public_key().public_bytes_raw()
        self.file = f'{folder}/{name}.json'
        with open(self.file, 'w') as file:
            json.dump(list(self.secret.private_bytes_raw() + self.key), file)


def ask(method, *params):
    body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}).encode()
    request = urllib.request.Request(url, body, {'Content-Type': 'application/json'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=10) as answer:
        answer = json.load(answer)
    if 'error' in answer:
        raise RuntimeError(answer['error'])
    return answer['result']


def data_of(key):
    return base64.b64decode(ask('getAccountInfo', text_of(key), {'encoding': 'base64', 'commitment': 'confirmed'})['value']['data'][0])


def call(payer, program, named, writable, data=b''):
    """The result of a transaction that calls the program with these accounts, and what it cost"""
    keys = [payer.key] + named + [program]
    read_only = 1 if writable else 1 + len(named)
    blockhash = bytes_of(ask('getLatestBlockhash', {'commitment': 'confirmed'})['value']['blockhash'])
    accounts = range(1, 1 + len(named))
    message = (bytes([1, 0, read_only, len(keys)]) + b''.join(keys) + blockhash
               + bytes([1, len(keys) - 1, len(accounts), *accounts, len(data)]) + data)
    raw = b'\1' + payer.secret.sign(message) + message
    name = ask('sendTransaction', base64.b64encode(raw).decode(), {'encoding': 'base64', 'skipPreflight': True})
    for _ in range(150):
        status = ask('getSignatureStatuses', [name])['value'][0]
        if status and status['confirmationStatus'] in ('confirmed', 'finalized'):
            found = ask('getTransaction', name, {'commitment': 'confirmed', 'encoding': 'json'})['meta']
            return status['err'], found['computeUnitsConsumed']
        time.sleep(0.2)
    raise TimeoutError(name)


with tempfile.TemporaryDirectory() as folder:
    payer, program = Key(folder, 'payer'), Key(folder, 'program')
    ours, other = text_of(program.key), text_of(bytes(31) + b'\7')
    # Name, size, owner, writable, and the error wanted
    refused = {'InstructionError': [0, {'Custom': 2}]}
    cases = [
        ('eight bytes', 8, ours, True, None),
        ('more bytes', 200, ours, True, None),
        ('read-only', 8, ours, False, refused),
        ('too small', 7, ours, True, refused),
        ('empty', 0, ours, True, refused),
        ('lowest byte of the length is 0', 256, ours, True, refused),
        ("another program's account", 8, other, True, {'InstructionError': [0, 'ExternalAccountDataModified']}),
    ]
    options, accounts = [], []
    for name, size, owner, _, _ in cases:
        account = Key(folder, f'account{len(accounts)}').key
        accounts.append(account)
        path = f'{folder}/state{len(accounts)}.json'
        with open(path, 'w') as file:
            json.dump({'pubkey': text_of(account), 'account': {
                'lamports': 10**9, 'data': [base64.b64encode(b'\xA5' * size).decode(), 'base64'], 'owner': owner,
                'executable': False, 'rentEpoch': 0, 'space': size}}, file)
        options += ['--account', text_of(account), path]
    log = open(f'{folder}/log', 'w')
    validator = subprocess.Popen(
        [f'{release}/solana-test-validator', '--reset', '--quiet', '--bind-address', '127.0.0.1', '--rpc-port', str(port),
         '--faucet-port', str(port + 2), '--gossip-port', str(port + 3), '--dynamic-port-range', f'{port + 10}-{port + 40}',
         '--ledger', f'{folder}/ledger', '--mint', text_of(payer.key), *options], stdout=log, stderr=log)
    try:
        for _ in range(120):
            try:
                if ask('getSlot', {'commitment': 'confirmed'}) > 0:
                    break
            except OSError:
                pass
            time.sleep(0.5)
        environment = {name: value for name, value in os.environ.items() if 'proxy' not in name.lower()}
        subprocess.run([f'{release}/solana', 'program', 'deploy', '--url', url, '--keypair', payer.file, '--program-id',
                        program.file, '--commitment', 'confirmed', '--use-rpc', program_file], check=True, env=environment,
                       stdout=subprocess.DEVNULL)
        time.sleep(1)  # A program can be called from the next slot on.
        address = bytes_of(ask('getAccountInfo', ours, {'encoding': 'jsonParsed', 'commitment': 'confirmed'})
                           ['value']['data']['parsed']['info']['programData'])
        with open(program_file, 'rb') as file:
            assert data_of(address)[45:].rstrip(b'\0') == file.read().rstrip(b'\0'), 'another program is deployed'
        for (name, size, _, writable, wanted), account in zip(cases, accounts):
            earliest = struct.unpack_from('<q', data_of(bytes_of(CLOCK)), 32)[0]
            error, units = call(payer, program.key, [account], writable)
            latest = struct.unpack_from('<q', data_of(bytes_of(CLOCK)), 32)[0]
            assert error == wanted, (name, error)
            data = data_of(account)
            if wanted is None:
                assert earliest <= struct.unpack_from('<q', data)[0] <= latest, (name, data)
                data = b'\xA5' * 8 + data[8:]
            assert data == b'\xA5' * size, (name, data)
            print(f'{name}: as wanted, {units} compute units')
        # The first account counts, and no other changes.
        first, second = accounts[1], accounts[0]
        before = data_of(second)
        error, units = call(payer, program.key, [first, second], True)
        assert error is None and data_of(second) == before, error
        print(f'two accounts: as wanted, {units} compute units')
        # Without an account the program refuses, if the input is as long as what it reads first.
        error, units = call(payer, program.key, [], True, bytes(64))
        assert error == refused, error
        print(f'no account: as wanted, {units} compute units')
        error, units = call(payer, program.key, [], True)
        assert error == {'InstructionError': [0, 'ProgramFailedToComplete']}, error
        print(f'no account, and an input that ends too early: as wanted, {units} compute units')
    finally:
        validator.terminate()
        validator.wait()
with open(program_file, 'rb') as file:
    print(f'all {len(cases) + 3} calls of {hashlib.sha256(file.read()).hexdigest()} were right')
