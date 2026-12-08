"""Publish only the corrected 1.2.5 draft after the exact signed rehearsal."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from publish_rc import api, gh, release_assets, releases, verify_package

VERSION = "1.2.5"
TAG = "v" + VERSION
OLD = "0efe97d4891c99489cbf650915074cad6695895e"
PARK = "v1.2.5-withdrawn-0efe97d"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def git_tag():
    return subprocess.check_output(
        ["git", "ls-remote", "origin", "refs/tags/" + TAG], text=True
    ).split()


def move_tag(old, new):
    ref = "refs/tags/" + TAG
    subprocess.run(
        ["git", "push", f"--force-with-lease={ref}:{old}", "origin", f"{new}:{ref}"],
        check=True,
    )
    require(git_tag() == [new, ref], "Updated tag did not match the expected revision")


def edit(endpoint, **data):
    return json.loads(subprocess.check_output(
        ["gh", "api", "--method", "PATCH", endpoint, "--input", "-"],
        input=json.dumps(data), text=True, encoding="utf-8",
    ))


def main():
    commit, folder = sys.argv[1:]
    require(re.fullmatch(r"[0-9a-f]{40}", commit) and commit != OLD, "Unpinned candidate")
    repo = os.environ["REPO"]
    require(repo.lower() == "hwigoat/hwigoat-rust", "Unexpected repository")
    path = f"repos/{repo}/releases"
    staging = "v1.2.5-polish-" + commit[:12]
    dist = Path(folder)
    notes = Path("release-notes/v1.2.5.md")
    require(notes.is_file() and notes.stat().st_size > 0, "Missing exact release notes")
    expected = verify_package(VERSION, dist, os.environ["UPDATE_PUBLIC_KEY"])

    def matching(name, rows):
        found = [r for r in rows if r["tag_name"] == name]
        require(len(found) <= 1, "Conflicting release identity")
        return found[0] if found else None

    rows = releases(repo)
    original = matching(TAG, rows)
    if original and not original["draft"]:
        release_assets(original, expected, TAG, commit)
        require(git_tag() == [commit, "refs/tags/" + TAG], "Published tag mismatch")
        print(original["html_url"])
        return
    require(original and original["draft"] and original["prerelease"] and original["target_commitish"] == OLD,
            "No exact previous unpublished 1.2.5 draft; refused to alter release state")
    require(git_tag() == [OLD, "refs/tags/" + TAG], "Unexpected existing 1.2.5 tag")
    require(matching(PARK, rows) is None, "Withdrawn draft archival label already exists")
    for r in rows:
        t = re.fullmatch(r"v([0-9]+)\.([0-9]+)\.([0-9]+)", r["tag_name"])
        require(not t or r["draft"] or tuple(map(int, t.groups())) <= (1, 2, 5),
                "A newer version is already public")

    staged = matching(staging, rows)
    if staged is None:
        gh("release", "create", staging, *[str(dist/n) for n in expected], "--repo", repo,
           "--target", commit, "--title", "Hwigoat Rust 1.2.5 | Release Candidate",
           "--draft", "--prerelease", "--latest=false", "--notes-file", str(notes))
        staged = matching(staging, releases(repo))
    require(staged and staged["draft"], "No private candidate draft")
    staged_path = f"{path}/{staged['id']}"
    old_path = f"{path}/{original['id']}"
    release_assets(api(staged_path), expected, staging, commit)
    latest_old = api(old_path)
    require(latest_old["draft"] and latest_old["tag_name"] == TAG and latest_old["target_commitish"] == OLD,
            "Previous draft changed during staging")
    try:
        edited = edit(old_path, tag_name=PARK)
        require(edited["draft"] and edited["tag_name"] == PARK, "Could not retain withdrawn draft")
        move_tag(OLD, commit)
        edited = edit(staged_path, tag_name=TAG, target_commitish=commit)
        require(edited["draft"], "The corrected release must remain private until verification")
        release_assets(edited, expected, TAG, commit)
        require(git_tag() == [commit, "refs/tags/" + TAG], "Tag changed before publication")
        published = edit(staged_path, draft=False, prerelease=True, make_latest="false")
        require(not published["draft"], "Publication was not confirmed")
        release_assets(published, expected, TAG, commit)
        print(published["html_url"])
    except Exception:
        # Query authoritative state before attempting any rollback. If it was
        # already published (including after a timeout), leave it untouched.
        status = api(staged_path)
        if status["draft"]:
            if status["tag_name"] == TAG:
                edit(staged_path, tag_name=staging)
            if git_tag() == [commit, "refs/tags/" + TAG]:
                move_tag(commit, OLD)
            if api(old_path)["tag_name"] == PARK:
                edit(old_path, tag_name=TAG)
        raise


if __name__ == "__main__":
    main()
