"""Check a fresh Drive File response against a local copy. Never sync or share."""

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


class Unverified(ValueError):
    """A safe reason to display even when the provider metadata is private."""

    status = "Unverified"


class NotPrivate(Unverified):
    """The provider reports access beyond the owner."""

    status = "Not private"


class Stale(Unverified):
    """The provider payload is older and has different content."""

    status = "Stale"


class Failed(Unverified):
    """The live lookup returned an error."""

    status = "Failed"


def _check(local: Path, parent: str, file: dict, expected_id: str | None = None) -> str:
    """Return exactly the provider's URL or raise without disclosing a candidate link."""
    if not isinstance(file, dict):
        raise Unverified("provider did not return a file")
    if "error" in file:
        error = file["error"]
        code = error.get("code") if isinstance(error, dict) else None
        raise Failed(
            {403: "permission denied", 404: "file not found"}.get(
                code, "provider lookup failed"
            )
        )
    identifier = file.get("id", "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", identifier) or (
        expected_id and identifier != expected_id
    ):
        raise Unverified("missing or different file ID")
    if (
        not parent
        or file.get("name") != local.name
        or file.get("parents") != [parent]
        or file.get("trashed") is not False
    ):
        raise Unverified("wrong filename, folder or trash status")

    permissions = file.get("permissions")
    if isinstance(permissions, list):
        for entry in permissions:
            if isinstance(entry, dict) and entry.get("type") == "anyone":
                reason = (
                    "public access"
                    if entry.get("allowFileDiscovery")
                    else "anyone with the link has access"
                )
                raise NotPrivate(reason)
        for entry in permissions:
            if isinstance(entry, dict) and entry.get("role") in {
                "reader",
                "commenter",
                "writer",
                "organizer",
                "fileOrganizer",
            }:
                who = {
                    "domain": "a domain",
                    "group": "a group",
                    "user": "another user",
                }.get(entry.get("type"), "an additional principal")
                raise NotPrivate(who + " has access")
    if file.get("shared") is True:
        raise NotPrivate("additional access reported")
    if (
        file.get("ownedByMe") is not True
        or file.get("shared") is not False
        or file.get("nextPageToken")
        or file.get("incompleteSearch")
        or not isinstance(permissions, list)
        or len(permissions) != 1
        or not isinstance(permissions[0], dict)
        or permissions[0].get("type") != "user"
        or permissions[0].get("role") != "owner"
        or permissions[0].get("deleted")
        or permissions[0].get("pendingOwner")
        or any(
            detail.get("inherited")
            for detail in permissions[0].get("permissionDetails", [])
        )
        or ("permissionIds" in file and len(file["permissionIds"]) != 1)
    ):
        raise Unverified("owner-only access could not be established")

    stat = local.stat()
    changed = datetime.fromisoformat(file.get("modifiedTime", ""))
    if changed.tzinfo is None:
        raise Unverified("missing provider time zone")
    remote_hash = file.get("sha256Checksum", "")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", remote_hash) or not re.fullmatch(
        r"[0-9]+", str(file.get("size"))
    ):
        raise Unverified("missing checksum or size")
    with local.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    current = local.stat()
    if (
        current.st_ino != stat.st_ino
        or current.st_mtime_ns != stat.st_mtime_ns
        or current.st_size != stat.st_size
    ):
        raise Unverified("local file changed during verification")
    # Rebuilding identical bytes can advance only the local modification time.
    if str(stat.st_size) != str(file["size"]) or remote_hash.lower() != checksum:
        if changed.timestamp() < stat.st_mtime:
            raise Stale("older content differs")
        raise Unverified("size or checksum mismatch")

    url = file.get("webViewLink", "")
    parsed = urlsplit(url)
    query = parse_qs(parsed.query, keep_blank_values=True)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "drive.google.com"
        or parsed.fragment
        or any(ord(c) <= 32 or ord(c) > 126 for c in url)
        or not (
            parsed.path == f"/file/d/{identifier}/view"
            or (parsed.path == "/open" and query.get("id") == [identifier])
        )
        or ("id" in query and query["id"] != [identifier])
        or set(query) - {"id", "usp", "resourcekey", "authuser"}
    ):
        raise Unverified("provider URL is missing or points elsewhere")
    return url


def main() -> int:
    """Validate the provider response for one requested file.

    Returns
    -------
    int
        Zero when verified, two when the local file is the only safe handoff.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("local", type=Path)
    parser.add_argument("--parent", required=True, help="expected Drive folder ID")
    parser.add_argument("--id", help="expected Drive file ID if known")
    parser.add_argument(
        "--metadata", type=Path, help="current Drive File JSON with all permissions"
    )
    args = parser.parse_args()
    try:
        if not args.metadata:
            raise Unverified("provider unavailable")
        file = json.loads(args.metadata.read_text(encoding="utf-8"))
        url = _check(args.local, args.parent, file, args.id)
    except (ValueError, AttributeError, TypeError, OverflowError, OSError) as exc:
        reason = str(exc) if isinstance(exc, Unverified) else "incomplete evidence"
        status = exc.status if isinstance(exc, Unverified) else "Unverified"
        print(f"{status} ({reason}). Use the local file.", file=sys.stderr)
        return 2
    print(url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
