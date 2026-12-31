"""The exact discovery destinations an applicant can enroll."""

from .config import Board


PROVIDERS = ("exa", "searxng", "himalayas", "directory", "boards")
DEFAULT_BOARDS = ("greenhouse:gitlab", "ashby:linear", "lever:waabi",
                  "greenhouse:reddit", "ashby:notion", "lever:veeva")


def validate(providers, board_ids):
    if (type(providers) is not list or not 1 <= len(providers) <= len(PROVIDERS)
            or any(type(p) is not str or p not in PROVIDERS for p in providers)
            or len(set(providers)) != len(providers) or "boards" in providers[:-1]):
        raise ValueError("Choose unique search providers with boards last if selected.")
    if (type(board_ids) is not list or len(board_ids) > 6
            or bool(board_ids) != ("boards" in providers)):
        raise ValueError("Set one to six board IDs only when boards is selected.")
    for item in board_ids:
        if type(item) is not str or len(item) > len("greenhouse:") + 100 or item != item.lower():
            raise ValueError("Use lowercase provider:slug board IDs.")
        provider, _, slug = item.partition(":")
        if provider not in ("greenhouse", "ashby", "lever"):
            raise ValueError("Choose a Greenhouse, Ashby or Lever board.")
        Board(provider, slug, slug)
    if len(set(board_ids)) != len(board_ids):
        raise ValueError("Choose unique board IDs.")
