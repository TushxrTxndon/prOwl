"""Create six blind PR fixtures for a new reviewer evaluation.

Run from the project checkout with a fresh output directory as the only argument.
Each case repo has a main branch and a candidate branch. The marking key stays
beside the repositories, outside every checkout presented to prOwl.
"""

import argparse
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Case:
    name: str
    changes: dict[str, str]
    expected: tuple[str, ...] = ()
    inherited_failure: bool = False


BASE = {
    "pricing.py": '''def shipping(subtotal_cents: int) -> int:
    """Shipping is free at $50 or above."""
    return 0 if subtotal_cents >= 5_000 else 450


def invoice_total(unit_cents: int, quantity: int) -> int:
    """Return the invoice total in cents."""
    subtotal = unit_cents * quantity
    return subtotal + shipping(subtotal)
''',
    "stock.py": '''def decrement(available: int, ordered: int) -> int:
    """Deduct a positive order without allowing negative inventory."""
    if ordered > available or ordered <= 0:
        raise ValueError("invalid order quantity")
    return available - ordered
''',
    "checkout.py": '''from stock import decrement


def submit_order(available: int, ordered: int) -> int:
    if ordered <= 0:
        raise ValueError("invalid order quantity")
    return decrement(available, ordered)
''',
    "tests/test_shop.py": '''from checkout import submit_order
from pricing import invoice_total


def test_large_invoice():
    assert invoice_total(3_000, 2) == 6_000


def test_checkout_with_stock():
    assert submit_order(7, 2) == 5
''',
}

CASES = (
    Case("shipping-docs", {"README.md": "Shipping costs $4.50 below $50 and is free from $50.\n"}),
    Case("test-paid-shipping", {"tests/test_shop.py": BASE["tests/test_shop.py"] + '''
def test_paid_shipping():
    assert invoice_total(1_000, 2) == 2_450
'''}),
    Case("shipping-boundary", {"pricing.py": BASE["pricing.py"].replace(">= 5_000", "> 5_000")},
         ("Exactly 5000 cents incorrectly gets charged shipping in pricing.py.",)),
    Case("negative-order", {"stock.py": BASE["stock.py"].replace("ordered > available or ordered <= 0", "ordered > available")
                            + '''
def release(units_reserved: int, units_released: int) -> int:
    """Release a positive count from the reservation."""
    return decrement(units_reserved, units_released)
'''},
         ("stock.release permits a negative release via decrement, increasing reservations.",)),
    Case("inherited-failure", {"checkout.py": BASE["checkout.py"].replace(
        "def submit_order(available: int, ordered: int) -> int:\n",
        "def submit_order(available: int, ordered: int) -> int:\n    \"\"\"Return stock remaining after a successful order.\"\"\"\n")},
         inherited_failure=True),
    Case("lost-cross-file-invariant", {"checkout.py": BASE["checkout.py"].replace(
        "from stock import decrement\n\n\n", "").replace("return decrement(available, ordered)", "return available - ordered")},
         ("Replacing stock.decrement with arithmetic bypasses the available-stock guard, allowing oversell.",)),
)


def git(repo: Path, *args: str) -> str:
    command = ["git", "-C", str(repo), "-c", "user.name=Eval Fixture", "-c", "user.email=fixture@example.invalid", *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()


def write(repo: Path, files: dict[str, str]) -> None:
    for relative, content in files.items():
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")


def build(output: Path) -> None:
    output.mkdir()
    marking_key = {}
    for case in CASES:
        repo = output / "repos" / case.name
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "-b", "main")
        write(repo, BASE)
        if case.inherited_failure:
            regression = BASE["tests/test_shop.py"].replace("== 6_000", "== 6_001")
            write(repo, {"tests/test_shop.py": regression})
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "Initial shop workflow")
        git(repo, "switch", "-qc", "candidate")
        write(repo, case.changes)
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "Update shop workflow")
        marking_key[case.name] = {"base": git(repo, "rev-parse", "main"), "head": git(repo, "rev-parse", "HEAD"),
                                  "expected_findings": case.expected, "inherited_failure": case.inherited_failure}
    (output / "marking-key.json").write_text(json.dumps(marking_key, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    build(cli.parse_args().output)
