"""The demo repo: a small shop library with a real bug on main and an open pull-request branch."""
import os
import shutil
import stat
import subprocess
from pathlib import Path

from .trace import ROOT

PR_BRANCH = "pr/42-partial-refunds"
# The real problems are for the review (unchecked amount, float money, wrong status on a partial refund, no tests).
# The misspelt comment and the trailing whitespace are cosmetic: the only things the agent may fix itself.
TRAILING = " " * 3  # written out, so editors that strip trailing whitespace cannot remove the demo's cosmetic problem
PR_CHANGE = f'''
    def refund(self, amount: float) -> None:
        """Refund part or all of a paid order."""
        # substract the refund from what the custmer paid
        self.paid = self.paid - amount{TRAILING}
        self.status = "refunded"
'''
PR_MESSAGE = ("Add partial refunds\n\nCustomers keep asking support for partial refunds, so this adds Order.refund().\n"
              "Small change, tests to follow in a later PR.")


def rmtree(path: Path) -> None:
    shutil.rmtree(path, onexc=lambda f, p, e: (os.chmod(p, stat.S_IWRITE), f(p)))  # git objects are read-only on Windows


def make_demo_repo(dst: Path) -> None:
    if dst.exists():
        rmtree(dst)
    shutil.copytree(ROOT / "examples" / "shop-api", dst)

    def git(*args, who=("Sam Maintainer", "sam@shop.invalid")):
        subprocess.run(["git", "-c", f"user.name={who[0]}", "-c", f"user.email={who[1]}", "-c", "core.autocrlf=false",
                        "-C", str(dst), *args], check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "Tidy pricing module")
    git("checkout", "-q", "-b", PR_BRANCH)
    with (dst / "shop" / "orders.py").open("a", encoding="utf-8", newline="\n") as f:
        f.write(PR_CHANGE)
    git("commit", "-q", "-am", PR_MESSAGE, who=("Dana Dev", "dana@shop.invalid"))
    git("checkout", "-q", "main")
