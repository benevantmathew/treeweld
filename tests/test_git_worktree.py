import os
import subprocess
import tempfile
import unittest

from treeweld.core.git_worktree import (
    WorktreeError, create_worktree, destination_path, discover_repository,
    attach_worktree_branch, linked_worktrees, list_worktrees, parse_worktrees, plan_branch_checkout,
    remove_worktree, resolve_checkout_branch,
    resolve_commit, validate_worktree,
)


def git(path, *args):
    return subprocess.check_output(["git", "-C", path, *args], stderr=subprocess.PIPE)


def make_repo(path):
    os.mkdir(path)
    git(path, "init", "-b", "main")
    git(path, "config", "user.name", "Treeweld Test")
    git(path, "config", "user.email", "test@example.invalid")
    with open(os.path.join(path, "tracked.txt"), "w", encoding="utf-8") as stream:
        stream.write("initial\n")
    git(path, "add", "tracked.txt")
    git(path, "commit", "-m", "initial")
    return path


class GitWorktreeTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.parent = scratch.name
        self.root = make_repo(os.path.join(self.parent, "main repo"))
        self.repo = discover_repository(self.root)

    def test_nul_porcelain_preserves_whitespace_and_states(self):
        branch, detached, bare = parse_worktrees(
            b"worktree /tmp/ a\n b \0HEAD abcd\0branch refs/heads/main\0locked reason here\0\0"
            b"worktree /tmp/b\0HEAD ef12\0detached\0prunable\0\0worktree /tmp/c\0bare\0\0"
        )
        self.assertEqual((branch.path, branch.branch, branch.locked), ("/tmp/ a\n b ", "main", True))
        self.assertTrue(detached.detached and detached.prunable)
        self.assertEqual(detached.head, "ef12")
        self.assertTrue(bare.bare)

    def test_discovery_and_matching_with_real_linked_worktree(self):
        linked = os.path.join(self.parent, "linked with spaces ")
        git(self.root, "worktree", "add", "-b", "topic", linked)
        nested = os.path.join(self.root, "nested")
        os.mkdir(nested)
        repo = discover_repository(nested)
        self.assertEqual(repo.root, self.root)
        self.assertEqual(discover_repository(linked).common_dir, repo.common_dir)
        self.assertEqual(validate_worktree(repo, linked).branch, "topic")
        self.assertEqual({tree.path for tree in list_worktrees(repo)}, {linked, self.root})
        with self.assertRaises(WorktreeError):
            validate_worktree(repo, nested)
        unrelated = make_repo(os.path.join(self.parent, "unrelated"))
        with self.assertRaises(WorktreeError):
            validate_worktree(repo, unrelated)
        os.rename(linked, linked + "moved")
        self.assertEqual([tree.path for tree in list_worktrees(repo)], [self.root])

    def test_create_detached_from_checked_out_branch_leaves_original_head_and_index(self):
        with open(os.path.join(self.root, "tracked.txt"), "a", encoding="utf-8") as stream:
            stream.write("staged only\n")
        git(self.root, "add", "tracked.txt")
        before_head = git(self.root, "symbolic-ref", "HEAD")
        index = os.path.join(self.repo.common_dir, "index")
        with open(index, "rb") as stream:
            before_index = stream.read()
        commit = resolve_commit(self.repo, "main")
        git(self.root, "tag", "compare")
        self.assertEqual(resolve_commit(self.repo, "compare"), commit)
        target = destination_path(self.parent, "new comparison ")
        worktree = create_worktree(self.repo, target, commit)
        self.assertTrue(worktree.detached)
        self.assertEqual(worktree.head, commit)
        self.assertEqual(git(target, "rev-parse", "HEAD").decode().strip(), commit)
        with open(os.path.join(target, "tracked.txt"), encoding="utf-8") as stream:
            self.assertEqual(stream.read(), "initial\n")
        self.assertEqual(git(self.root, "symbolic-ref", "HEAD"), before_head)
        with open(index, "rb") as stream:
            self.assertEqual(stream.read(), before_index)

    def test_create_directly_attached_to_local_branch(self):
        git(self.root, "branch", "topic/compare")
        git(self.root, "tag", "topic/compare")
        target = destination_path(self.parent, "attached checkout")
        branch = "topic/compare"
        commit = resolve_checkout_branch(self.repo, branch)
        item = create_worktree(self.repo, target, commit, branch=branch)
        self.assertEqual(item.branch, branch)
        self.assertFalse(item.detached)
        self.assertEqual(git(target, "symbolic-ref", "HEAD"), b"refs/heads/topic/compare\n")
        self.assertEqual(git(self.root, "symbolic-ref", "HEAD"), b"refs/heads/main\n")

    def test_remote_ref_creates_local_tracking_branch_directly(self):
        git(self.root, "remote", "add", "origin", os.path.join(self.parent, "not contacted"))
        remote = "refs/remotes/origin/team/topic"
        git(self.root, "update-ref", remote, "HEAD")
        checkout = plan_branch_checkout(self.repo, "origin/team/topic")
        target = destination_path(self.parent, "remote checkout")
        create_worktree(self.repo, target, checkout.commit, branch="origin/team/topic", checkout=checkout)
        self.assertEqual(git(target, "symbolic-ref", "HEAD"), b"refs/heads/team/topic\n")
        self.assertEqual(git(target, "rev-parse", "--symbolic-full-name", "@{upstream}"), remote.encode() + b"\n")
        with self.assertRaisesRegex(WorktreeError, "already checked out"):
            plan_branch_checkout(self.repo, "origin/team/topic")

    def test_attach_existing_detached_checkout_preserves_edits(self):
        git(self.root, "remote", "add", "origin", os.path.join(self.parent, "not contacted"))
        git(self.root, "update-ref", "refs/remotes/origin/topic", "HEAD")
        checkout = plan_branch_checkout(self.repo, "origin/topic")
        target = destination_path(self.parent, "detached checkout")
        create_worktree(self.repo, target, checkout.commit)
        tracked = os.path.join(target, "tracked.txt")
        with open(tracked, "a", encoding="utf-8") as stream:
            stream.write("keep this edit\n")
        item = attach_worktree_branch(self.repo, target, "origin/topic", checkout)
        self.assertEqual(item.branch, "topic")
        self.assertEqual(git(target, "rev-parse", "--symbolic-full-name", "@{upstream}"), b"refs/remotes/origin/topic\n")
        with open(tracked, encoding="utf-8") as stream:
            self.assertTrue(stream.read().endswith("keep this edit\n"))

    def test_attach_never_falls_back_or_creates_a_branch(self):
        git(self.root, "tag", "tag-only")
        git(self.root, "update-ref", "refs/remotes/origin/feature", "HEAD")
        target = destination_path(self.parent, "not created")
        before = git(self.root, "worktree", "list", "--porcelain", "-z")
        commit = resolve_commit(self.repo, "HEAD")
        for branch in ("main", "tag-only", "origin/feature"):
            with self.subTest(branch=branch), self.assertRaises(WorktreeError):
                create_worktree(self.repo, target, commit, branch=branch)
        git(self.root, "branch", "moving")
        git(self.root, "commit", "--allow-empty", "-m", "move branch target")
        git(self.root, "branch", "-f", "moving", "HEAD")
        with self.assertRaisesRegex(WorktreeError, "moved since confirmation"):
            create_worktree(self.repo, target, commit, branch="moving")
        after = git(self.root, "worktree", "list", "--porcelain", "-z")
        self.assertEqual(before.count(b"worktree "), after.count(b"worktree "))
        self.assertFalse(os.path.lexists(target))

    def test_remove_clean_linked_worktree_but_keep_checked_out_branch(self):
        linked = os.path.join(self.parent, "remove this ")
        git(self.root, "worktree", "add", "-b", "topic", linked)
        worktree = linked_worktrees(self.repo)[0]
        primary = validate_worktree(self.repo, self.root)
        with self.assertRaises(WorktreeError):
            remove_worktree(self.repo, primary)
        with self.assertRaises(WorktreeError):
            remove_worktree(discover_repository(linked), worktree)
        self.assertEqual(remove_worktree(self.repo, worktree), linked)
        self.assertFalse(os.path.lexists(linked))
        self.assertFalse(linked_worktrees(self.repo))
        self.assertEqual(git(self.root, "rev-parse", "topic"), git(self.root, "rev-parse", "HEAD"))

    def test_remove_rejects_locked_dirty_untracked_and_ignored_worktrees(self):
        linked = os.path.join(self.parent, "protected")
        git(self.root, "worktree", "add", "--detach", linked)
        git(self.root, "worktree", "lock", linked)
        with self.assertRaisesRegex(WorktreeError, "locked"):
            remove_worktree(self.repo, linked_worktrees(self.repo)[0])
        git(self.root, "worktree", "unlock", linked)
        exclude = os.path.join(self.repo.common_dir, "info", "exclude")
        with open(exclude, "a", encoding="utf-8") as stream:
            stream.write("\nignored.txt\n")
        worktree = linked_worktrees(self.repo)[0]
        for name in ("plain.txt", "ignored.txt", "tracked.txt"):
            with self.subTest(name=name):
                path = os.path.join(linked, name)
                with open(path, "w", encoding="utf-8") as stream:
                    stream.write("keep my data\n")
                with self.assertRaisesRegex(WorktreeError, "changes|untracked|ignored"):
                    remove_worktree(self.repo, worktree)
                self.assertTrue(os.path.exists(path))
                if name != "tracked.txt":
                    os.unlink(path)
        self.assertEqual(linked_worktrees(self.repo), [worktree])

    def test_invalid_ref_and_destination_dont_register_a_worktree(self):
        before = git(self.root, "worktree", "list", "--porcelain", "-z")
        for ref in ("no-such-ref", "--help", ""):
            with self.subTest(ref=ref), self.assertRaises(WorktreeError):
                resolve_commit(self.repo, ref)
        for name in ("..", ".", "", "   ", "../escape", "/absolute", "nested/child", "main repo"):
            with self.subTest(name=name), self.assertRaises(WorktreeError):
                destination_path(self.parent, name)
        os.symlink(os.path.join(self.parent, "missing"), os.path.join(self.parent, "dangling"))
        with self.assertRaises(WorktreeError):
            destination_path(self.parent, "dangling")
        target = destination_path(self.parent, "collision")
        os.mkdir(target)
        with self.assertRaisesRegex(WorktreeError, "already exists"):
            create_worktree(self.repo, target, resolve_commit(self.repo, "HEAD"))
        self.assertEqual(git(self.root, "worktree", "list", "--porcelain", "-z"), before)
