import json
import sys

from .discovery import score


def main():
    print(json.dumps(score(json.load(sys.stdin))))
