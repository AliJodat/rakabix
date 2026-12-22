"""Create the initial, private Compose .env without logging or replacing credentials."""
import argparse
import ipaddress
import os
import re
import secrets
from pathlib import Path


def domain(value):
    name = value.strip().lower()
    try:
        ipaddress.ip_address(name)
    except ValueError:
        labels = name.split('.')
        if (len(name) <= 253 and len(labels) >= 2 and not labels[-1].isdigit()
                and all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part) for part in labels)):
            return name
    raise argparse.ArgumentTypeError('Use a public DNS name only (no protocol, IP, port or path).')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('domain', type=domain)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    lines = (root / '.env.example').read_text(encoding='utf-8').splitlines()
    values = {'DOMAIN': args.domain, 'DJANGO_SECRET_KEY': secrets.token_hex(48),
              'POSTGRES_PASSWORD': secrets.token_hex(32)}
    for key, value in values.items():
        if lines.count(key + '=') != 1:
            parser.error(f'Unexpected template for {key}. Check .env.example.')
        lines[lines.index(key + '=')] += value
    try:
        fd = os.open(root / '.env', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        parser.error('.env exists. Not overwritten; edit it on the server instead.')
    with os.fdopen(fd, 'w', encoding='utf-8') as target:
        target.write('\n'.join(lines) + '\n')
    print('Created .env. Payments and Bale are not configured yet.')


if __name__ == '__main__':
    main()
