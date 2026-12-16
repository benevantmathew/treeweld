"""Discover, create, and safely remove local Git worktrees."""

from dataclasses import dataclass
import os
import re
import subprocess


class WorktreeError(Exception):
    """The requested Git operation or path validation failed."""


@dataclass(frozen=True)
class Repository:
    root: str
    common_dir: str


@dataclass(frozen=True)
class Worktree:
    path: str
    head: str = ""
    branch: str | None = None
    detached: bool = False
    bare: bool = False
    locked: bool = False
    prunable: bool = False


def _git(root, *args):
    env = os.environ.copy()
    # Select the repository by directory, not by an inherited shell Git context.
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
                "GIT_QUARANTINE_PATH", "GIT_PREFIX"):
        env.pop(key, None)
    env.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    try:
        result = subprocess.run(["git", "-C", root, *args], capture_output=True,
                                stdin=subprocess.DEVNULL, env=env, check=False)
    except OSError as exc:
        raise WorktreeError(f"Could not run Git: {exc}") from exc
    if result.returncode:
        raise WorktreeError(os.fsdecode(result.stderr).strip() or f"Git exited with status {result.returncode}.")
    return result.stdout


def _git_path(root, flag):
    return os.path.realpath(os.fsdecode(_git(root, "rev-parse", "--path-format=absolute", flag)).removesuffix("\n"))


def discover_repository(path):
    return Repository(_git_path(path, "--show-toplevel"), _git_path(path, "--git-common-dir"))


def parse_worktrees(data):
    worktrees = []
    for record in data.split(b"\0\0"):
        fields = {}
        for item in record.split(b"\0"):
            key, _, value = item.partition(b" ")
            fields[key] = os.fsdecode(value)
        if path := fields.get(b"worktree"):
            worktrees.append(Worktree(path, fields.get(b"HEAD", ""),
                                      (fields.get(b"branch") or "").removeprefix("refs/heads/") or None,
                                      b"detached" in fields, b"bare" in fields, b"locked" in fields,
                                      b"prunable" in fields))
    return worktrees


def _matches(repo, path):
    try:
        candidate = discover_repository(path)
        return os.path.samefile(path, candidate.root) and os.path.samefile(repo.common_dir, candidate.common_dir)
    except (OSError, WorktreeError):
        return False


def _registered_worktrees(repo):
    return parse_worktrees(_git(repo.root, "worktree", "list", "--porcelain", "-z"))


def list_worktrees(repo):
    records = _registered_worktrees(repo)
    return [item for item in records if not (item.bare or item.prunable)
            and os.path.isabs(item.path) and os.path.isdir(item.path)
            and os.access(item.path, os.R_OK | os.X_OK) and _matches(repo, item.path)]


def validate_worktree(repo, path):
    target = os.path.realpath(path)
    for item in list_worktrees(repo):
        if os.path.realpath(item.path) == target:
            return item
    raise WorktreeError("Select an accessible registered worktree root from the left folder's repository.")


def linked_worktrees(repo):
    # Porcelain lists the primary worktree first, whether it is bare or not.
    return [item for item in _registered_worktrees(repo)[1:]
            if os.path.realpath(item.path) != repo.root]


def check_removal(repo, selected):
    if discover_repository(repo.root) != repo:
        raise WorktreeError("The left repository changed. Open the comparison again.")
    records = _registered_worktrees(repo)
    target = os.path.realpath(selected.path)
    if not os.path.isabs(selected.path) or target != selected.path or target == repo.root:
        raise WorktreeError(f"Refusing to remove the left checkout or a redirected path: {selected.path}")
    item = next((item for item in records[1:] if item.path == target), None)
    if item is None or item.bare or item.prunable or not _matches(repo, target):
        raise WorktreeError(f"Not an accessible registered linked worktree: {target}")
    if item.locked:
        raise WorktreeError(f"Worktree is locked: {target}")
    if item != selected:
        raise WorktreeError(f"Worktree branch or HEAD changed since confirmation: {target}")
    protected = [repo.common_dir, *(os.path.realpath(other.path) for other in records if other.path != target)]
    if any(os.path.commonpath((target, path)) == target for path in protected):
        raise WorktreeError(f"Worktree contains another checkout or Git metadata: {target}")
    if _git(target, "--no-optional-locks", "status", "--porcelain=v1", "-z",
            "--ignore-submodules=none", "--untracked-files=all", "--ignored"):
        raise WorktreeError(f"Worktree has changes, untracked files, or ignored files: {target}")
    return target


def remove_worktree(repo, selected):
    target = check_removal(repo, selected)
    _git(repo.root, "worktree", "remove", "--", target)
    if os.path.lexists(target) or any(item.path == target for item in _registered_worktrees(repo)):
        raise WorktreeError(f"Could not verify removal of {target}.")
    return target


def list_local_branches(repo):
    result = _git(repo.root, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads/")
    return os.fsdecode(result).splitlines()


def list_remote_branches(repo):
    result = _git(repo.root, "for-each-ref", "--format=%(refname:lstrip=2)%00%(symref)", "refs/remotes/")
    entries = (line.split("\0", 1) for line in os.fsdecode(result).splitlines())
    return [name for name, symbolic in entries if not symbolic]


def list_branches(repo):
    """Local branches first, then remote-tracking branches (e.g. "origin/feature")."""
    locals_ = list_local_branches(repo)
    return locals_ + [f"refs/remotes/{name}" if name in locals_ else name for name in list_remote_branches(repo)]


def _branch_in_use(repo, branch):
    return any(item.branch == branch for item in _registered_worktrees(repo) if not item.bare)


@dataclass(frozen=True)
class BranchCheckout:
    name: str
    commit: str
    upstream: str | None = None
    create: bool = False


def plan_branch_checkout(repo, ref):
    locals_ = list_local_branches(repo)
    local = ref.removeprefix("refs/heads/")
    upstream = None
    if not ref.startswith("refs/remotes/") and local in locals_:
        branch = local
        commit = resolve_commit(repo, f"refs/heads/{branch}")
    else:
        tracking = ref.removeprefix("refs/remotes/")
        remotes = os.fsdecode(_git(repo.root, "remote")).splitlines()
        remote = max((name for name in remotes if tracking.startswith(name + "/")), key=len, default=None)
        if ref.startswith("refs/heads/") or remote is None or tracking not in list_remote_branches(repo):
            raise WorktreeError("Check out branch requires a local or remote-tracking branch, not a tag or commit.")
        branch = tracking[len(remote) + 1:]
        upstream = f"refs/remotes/{tracking}"
        commit = resolve_commit(repo, upstream)
    if _branch_in_use(repo, branch):
        raise WorktreeError(f"Branch {branch} is already checked out. Use its existing worktree or compare detached.")
    if upstream and branch in locals_:
        if resolve_commit(repo, f"refs/heads/{branch}") != commit or _upstream(repo.root, branch) != upstream:
            raise WorktreeError(f"Local branch {branch} does not match {tracking} or track it. "
                                "Select the local branch explicitly or compare detached.")
    return BranchCheckout(branch, commit, upstream, branch not in locals_)


def _upstream(path, branch):
    return os.fsdecode(_git(path, "for-each-ref", "--format=%(upstream)",
                            f"refs/heads/{branch}")).strip()


def resolve_checkout_branch(repo, branch):
    return plan_branch_checkout(repo, branch).commit


def attach_worktree_branch(repo, destination, ref, expected):
    item = validate_worktree(repo, destination)
    if item.locked or not item.detached or item.head != expected.commit:
        raise WorktreeError("The worktree must still be unlocked and detached at the selected branch tip.")
    if plan_branch_checkout(repo, ref) != expected:
        raise WorktreeError("The branch changed since confirmation. Choose it again.")
    if expected.create:
        _git(destination, "switch", "--track", "-c", expected.name, "--", expected.upstream)
    else:
        _git(destination, "switch", "--no-guess", "--", expected.name)
    return _verify_branch(repo, destination, expected)


def _verify_branch(repo, destination, checkout):
    item = validate_worktree(repo, destination)
    if item.detached or item.branch != checkout.name or item.head != checkout.commit:
        raise WorktreeError("The worktree did not attach to the expected branch and commit.")
    if checkout.upstream and _upstream(destination, checkout.name) != checkout.upstream:
        raise WorktreeError("The branch upstream does not match the selected remote-tracking ref.")
    return item


def resolve_commit(repo, ref):
    if not ref.strip() or "\0" in ref:
        raise WorktreeError("Enter a branch, tag, or commit.")
    return os.fsdecode(_git(repo.root, "rev-parse", "--verify", "--end-of-options",
                            f"{ref}^{{commit}}")).removesuffix("\n")


def destination_path(parent, child):
    if not child.strip() or child in (".", "..") or "\0" in child or os.path.basename(child) != child:
        raise WorktreeError("Enter a single new folder name, not a path.")
    parent = os.path.realpath(parent)
    if not os.path.isdir(parent):
        raise WorktreeError("Select an existing parent folder.")
    destination = os.path.join(parent, child)
    if os.path.lexists(destination):
        raise WorktreeError("That destination already exists. Use Existing Worktree or Browse instead.")
    if os.path.dirname(os.path.realpath(destination)) != parent:
        raise WorktreeError("The destination must stay inside the selected parent folder.")
    return destination


def create_worktree(repo, destination, commit, *, branch=None, checkout=None):
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", commit):
        raise WorktreeError("A resolved commit ID is required.")
    destination = os.path.abspath(destination)
    parent, child = os.path.split(destination)
    if destination_path(parent, child) != destination:
        raise WorktreeError("The selected parent folder changed. Choose the destination again.")
    if os.path.commonpath((repo.common_dir, destination)) == repo.common_dir:
        raise WorktreeError("Do not create a worktree inside Git's metadata directory.")
    if discover_repository(repo.root) != repo:
        raise WorktreeError("The left repository changed. Open the comparison again.")

    if branch is not None:
        current = plan_branch_checkout(repo, branch)
        if current.commit != commit or (checkout is not None and checkout != current):
            raise WorktreeError("The branch moved since confirmation. Choose the branch again.")
        checkout = current
        if checkout.create:
            _git(repo.root, "worktree", "add", "--no-guess-remote", "--track", "-b", checkout.name,
                 "--", destination, checkout.upstream)
        else:
            # Git attaches an existing branch by short name, not refs/heads/NAME.
            _git(repo.root, "worktree", "add", "--no-guess-remote", "--", destination, checkout.name)
    else:
        _git(repo.root, "worktree", "add", "--detach", "--", destination, commit)

    try:
        worktree = validate_worktree(repo, destination)
        if worktree.head != commit or resolve_commit(discover_repository(destination), "HEAD") != commit:
            raise WorktreeError("The target HEAD does not match the selected commit.")
        if branch is not None:
            return _verify_branch(repo, destination, checkout)
        elif not worktree.detached:
            raise WorktreeError("The worktree was not created with a detached HEAD.")
    except WorktreeError as exc:
        raise WorktreeError(f"Git added a worktree at {destination}, but verification failed: {exc}") from exc
    return worktree
