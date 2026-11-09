"""`/extension/branches/?q=` — the substring search, and the four ways it could lie.

WHY A SECOND FILE: `test_extension_branches.py` pins the UNFILTERED list and is at 370 of
the 500-line ceiling. It also owns the fixture, so this file subclasses its `_Base` rather
than growing a second one — one encrypted credential, one origin claim, one token, both
suites.

The four failures this suite exists to catch, in order of how much they cost:

1. `q` INTERPOLATED INTO THE QUERY DOCUMENT. GraphQL takes it as a variable, and a document
   built by concatenation is injectable. This one rule replaced a URL-quoting call, a
   character reject list and an ask-wide/answer-narrow re-filter, so it carries all of
   their weight.
2. A 200 IS NOT SUCCESS. GraphQL reports failure as an `errors` array beside HTTP 200, and
   a repo it will not name as `repository: null` — what a wrong owner or a revoked token
   produces. Read as an empty answer, either tells a designer nothing matches what they
   typed, about a repository nothing here could see: the "we could not ask" versus "there
   is nothing to show" collapse `repo_branches`' header says it exists to prevent, arriving
   through a new door.
3. `totalCount` IS THE EXACT MATCH COUNT over the whole repo, and `truncated` is
   `len(branches) < total`. Approximating it re-opens the original bug — a picker announcing
   "this repo has 300" about a repo with five thousand branches.
4. `_repo_branch_cache` is keyed on `project.id` ALONE, so a search result written there is
   served to the UNFILTERED create-stream picker as the whole repo for five minutes. The
   other suite would not notice: its `setUp` clears the cache.

THE SEAM IS `requests.post`, not `get`. GraphQL is one POST to `/graphql`; a suite still
patching `get` would pass with green ticks against a fetcher that sends nothing at all.

DB-GATED, like its siblings. Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_branch_filter
"""

import os
import time
from unittest.mock import patch

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.utils import timezone

from devtools import repo_branches
from devtools.branch_naming_shape import BRANCH_MAX_LEN
from devtools.factories import project_connections
from devtools.models import Project

from .test_extension_branches import BRANCHES_URL, TOKEN, _Base, _Page
from .test_extension_ingest import ORIGIN


class _Graph:
    """The slice of `requests.Response` a GraphQL reply presents.

    `_Page` cannot stand in for it. It hard-codes `json()` to a LIST of `{'name': …}`, which
    is REST `/branches`; GraphQL answers with a nested object, names its nodes under
    `data.repository.refs`, and reports failure INSIDE a 200. A test written against `_Page`
    would pass against a fetcher that had learned none of that.

    `total` defaults to the node count — every match fitted in one page. Pass it to build the
    case that matters: more matches than sent.
    """

    def __init__(self, status=200, names=(), total=None, body=None):
        self.status_code = status
        if body is not None:
            self._body = body
            return
        nodes = [{'name': n} for n in names]
        refs = {'totalCount': len(nodes) if total is None else total, 'nodes': nodes}
        self._body = {'data': {'repository': {'refs': refs}}}

    def json(self):
        return self._body


def _many(count=100):
    return [f'feat/{i}' for i in range(count)]


class _FilterBase(_Base):
    def _get(self, origin=ORIGIN, token=None, q=None):
        query = {'origin': origin} if origin is not None else {}
        if q is not None:
            query['q'] = q
        return self.client.get(
            BRANCHES_URL, query, HTTP_AUTHORIZATION=f'Bearer {token or self.token}'
        )

    def _graphql(self, *replies):
        """Patch the GraphQL seam — POST, and nothing above it, so the whole reply reader
        (`errors`, a null repository, `totalCount`) runs for real."""
        return patch.object(repo_branches.requests, 'post', side_effect=list(replies))

    def _sent(self, post):
        """The JSON body this route handed `requests`."""
        return post.call_args[1]['json']

    def _search(self, q, *replies, origin=ORIGIN):
        with self._graphql(*replies):
            resp = self._get(origin, q=q)
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()


class TheQueryIsAVariableTests(_FilterBase):
    """THE security clause, and the one that replaced four mechanisms at once. `q` is JSON
    data beside a constant document; GitHub's parser never reads it as query syntax. A
    document assembled by concatenation would be injectable, and would need every escaping
    rule the old URL-path version carried."""

    HOSTILE = (
        'feat',
        'feat/nav',
        'feat nav',
        '.',
        '..',
        'feat*',
        'feat"} nodes { name } } } #',
        '$owner',
        '\\"',
        '功能/x',
        '100%',
        "') { id } }",
        '\n',
    )

    def test_the_typed_string_travels_in_variables_and_the_document_never_moves(self):
        """An EQUALITY against the module constant, not "q is not in the document" — that
        weaker form has a hole this suite fell into: `$owner` and a bare newline ARE
        substrings of a perfectly innocent document, so `assertNotIn` fails over them while
        nothing is wrong, and it would pass for an injected `feat`. Byte-identical to the
        constant is what actually forbids interpolation, for every input or for none."""
        for q in self.HOSTILE:
            with self.subTest(q=repr(q)):
                with self._graphql(_Graph(names=[])) as post:
                    self.assertEqual(self._get(q=q).status_code, 200, q)
                sent = self._sent(post)
                self.assertEqual(sent['variables']['q'], q)
                self.assertEqual(sent['query'], repo_branches._SEARCH)

    def test_an_injection_payload_is_nowhere_in_the_document(self):
        """The same claim in the shape a reader will look for, over a payload that would end
        the `query:` string literal and append fields of its own. It is not a substring of
        the constant, so its absence is evidence and not an accident of the wording."""
        q = 'x") { id } } } mutation { deleteRef(input: {refId: "1"'
        with self._graphql(_Graph(names=[])) as post:
            self.assertEqual(self._get(q=q).status_code, 200)
        sent = self._sent(post)
        self.assertNotIn(q, sent['query'])
        self.assertNotIn('deleteRef', sent['query'])
        self.assertEqual(sent['variables']['q'], q)

    def test_a_query_git_could_never_carry_is_now_just_a_query_with_no_hits(self):
        """The deletion this file is proudest of. v1 refused a table of characters with a
        400 because `q` landed in a URL path segment; there is none now, so a space or a `*`
        is just a search with no hits — answered by GitHub, not refused by us. Naming belongs
        to the user, and which bytes are in their branch names was never ours to rule on."""
        for q in ('feat nav', 'feat\tnav', '..', 'feat@{1}', 'feat^', 'feat?', '/feat', '.'):
            with self.subTest(q=repr(q)):
                body = self._search(q, _Graph(names=[]))
                self.assertEqual((body['branches'], body['total']), ([], 0))

    def test_the_owner_and_the_repo_are_variables_too(self):
        with self._graphql(_Graph(names=['feat/nav'])) as post:
            self.assertEqual(self._get(q='feat').status_code, 200)
        variables = self._sent(post)['variables']
        self.assertEqual((variables['owner'], variables['name']), ('acme', 'web-app'))
        self.assertNotIn('acme', self._sent(post)['query'])


class TheCallTests(_FilterBase):
    """What actually goes on the wire: a POST to the GraphQL endpoint carrying this
    project's own credential."""

    def test_a_search_posts_to_graphql_and_never_asks_the_rest_list(self):
        with self._graphql(_Graph(names=['feat/nav'])) as post:
            with patch.object(repo_branches.requests, 'get') as get:
                self.assertEqual(self._get(q='feat').status_code, 200)
        self.assertEqual(post.call_args[0][0], 'https://api.github.com/graphql')
        get.assert_not_called()

    def test_the_call_carries_this_projects_own_token(self):
        with self._graphql(_Graph(names=['feat/nav'])) as post:
            self._get(q='feat')
        headers = post.call_args[1]['headers']
        self.assertEqual(headers['Authorization'], f'Bearer {TOKEN}')
        # GraphQL has one version, so there is nothing to pin — and a header GitHub ignores
        # is a header a reader has to look up before believing it is inert.
        self.assertNotIn('X-GitHub-Api-Version', headers)

    def test_one_search_is_one_request_and_never_three_pages(self):
        """`totalCount` makes paging pointless: the honest answer to four thousand matches is
        the first hundred plus the true count, and the count is free."""
        with self._graphql(_Graph(names=_many(), total=4000)) as post:
            self.assertEqual(self._get(q='feat').status_code, 200)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(self._sent(post)['variables']['n'], repo_branches.PER_PAGE)

    def test_a_node_list_arrives_as_bare_branch_names(self):
        """`refPrefix` scopes the search, so GraphQL names its nodes without `refs/heads/` —
        the strip the REST endpoint needed is not just unnecessary, it would corrupt them."""
        body = self._search('feat', _Graph(names=['feat/nav', 'feat/login']))
        self.assertEqual(body['branches'], ['feat/nav', 'feat/login'])


class ATwoHundredIsNotSuccessTests(_FilterBase):
    """THE clause that replaced the 404 clause. GraphQL says 200 and puts the failure in the
    body, so every one of these is a 502 — "we could not ask" — and not an empty list."""

    def test_an_errors_array_beside_a_200_is_a_502(self):
        with (
            self._graphql(_Graph(body={'errors': [{'message': 'Bad credentials'}]})),
            self._quiet_5xx(),
        ):
            resp = self._get(q='feat')
        self.assertEqual(resp.status_code, 502, resp.content)
        self.assertIn('GitHub', resp.json()['detail'])

    def test_errors_win_even_when_data_came_with_them(self):
        """A partial `data` beside an error is not an answer a picker may present as one, so
        `errors` is checked BEFORE `data` — the ordering, pinned."""
        body = {
            'data': {'repository': {'refs': {'totalCount': 0, 'nodes': []}}},
            'errors': [{'message': 'rate limited'}],
        }
        with self._graphql(_Graph(body=body)), self._quiet_5xx():
            self.assertEqual(self._get(q='feat').status_code, 502)

    def test_a_null_repository_is_a_502_and_never_an_empty_list(self):
        """What a wrong owner, a renamed repo and a revoked token all produce. Drawn as "no
        branch matches" it claims something about the designer's repository that nothing here
        learned — the same lie the old endpoint's 404 told, in a new costume."""
        with self._graphql(_Graph(body={'data': {'repository': None}})), self._quiet_5xx():
            resp = self._get(q='feat')
        self.assertEqual(resp.status_code, 502, resp.content)
        self.assertNotIn('branches', resp.json())

    def test_a_null_data_is_the_same_502(self):
        with self._graphql(_Graph(body={'data': None})), self._quiet_5xx():
            self.assertEqual(self._get(q='feat').status_code, 502)

    def test_a_missing_refs_object_is_the_same_502(self):
        with self._graphql(_Graph(body={'data': {'repository': {}}})), self._quiet_5xx():
            self.assertEqual(self._get(q='feat').status_code, 502)

    def test_an_http_failure_is_still_a_502(self):
        with self._graphql(_Graph(status=500)), self._quiet_5xx():
            self.assertEqual(self._get(q='feat').status_code, 502)

    def test_a_timeout_is_a_502_and_never_a_500(self):
        with (
            patch.object(repo_branches.requests, 'post', side_effect=OSError('timed out')),
            self._quiet_5xx(),
        ):
            self.assertEqual(self._get(q='feat').status_code, 502)

    def test_no_github_connection_is_still_the_409_and_never_a_404(self):
        # "No credential" is now the absence of a CONNECTION: `ProjectCredential`
        # survives the consolidation holding app-env and vendor keys, so deleting it
        # would leave the GitHub token exactly where it is (Step 6b).
        project_connections(self.project).delete()
        with self._graphql(_Graph(names=['feat/nav'])) as post:
            resp = self._get(q='feat')
        self.assertEqual(resp.status_code, 409, resp.content)
        post.assert_not_called()


class TotalCountTests(_FilterBase):
    """The whole reason this replaced a prefix search: the EXACT number of matches in the
    repo, so the panel can stop guessing. The original bug — "this repo has 300" about a repo
    with thousands — is unreachable from an exact count."""

    def test_the_count_reaches_the_wire_as_total(self):
        body = self._search('feat', _Graph(names=_many(), total=4312))
        self.assertEqual(body['total'], 4312)
        self.assertEqual(len(body['branches']), 100)

    def test_truncated_is_exactly_fewer_sent_than_matched(self):
        for sent, total, expected in ((100, 4312, True), (100, 100, False), (3, 3, False)):
            with self.subTest(total=total):
                body = self._search('feat', _Graph(names=_many(sent), total=total))
                self.assertEqual(body['truncated'], expected)
                self.assertEqual(body['truncated'], len(body['branches']) < body['total'])

    def test_a_whole_answer_is_not_marked_short(self):
        """Three matches, three sent: the panel draws them with no note, because the list IS
        the answer."""
        body = self._search('feat', _Graph(names=['feat/nav', 'feat/login', 'feature']))
        self.assertEqual((body['total'], body['truncated']), (3, False))

    def test_nothing_matched_is_a_clean_200_with_a_zero_count(self):
        """`totalCount: 0` over the WHOLE repo — a complete answer, not a cap and not a
        failure. Its predecessor said this with an HTTP 404 that had to be decoded."""
        body = self._search('zzzznope', _Graph(names=[]))
        self.assertEqual(
            body,
            {
                'branches': [],
                'default_branch': 'develop',
                'truncated': False,
                'query': 'zzzznope',
                'match': 'substring',
                'total': 0,
            },
        )


class SharedCacheTests(_FilterBase):
    """`_repo_branch_cache` is keyed on `project.id` alone and read by
    `api_projects.list_project_branches`, whose contract is "the repo's branches". A search
    path that touched it either poisons that picker for five minutes or serves an unfiltered
    list back as a search result."""

    def _poison(self):
        entry = (time.time(), repo_branches.BranchFetch(['cached/only'], True, None))
        repo_branches._repo_branch_cache[self.project.id] = entry
        return entry

    def test_a_search_writes_nothing_to_the_shared_cache(self):
        self._search('feat', _Graph(names=['feat/nav']))
        self.assertEqual(repo_branches._repo_branch_cache, {})

    def test_a_truncated_search_writes_nothing_either(self):
        """The unfiltered path writes on BOTH its exits — the short page and the cap. The
        search path must write on neither of its own."""
        self._search('feat', _Graph(names=_many(), total=4312))
        self.assertEqual(repo_branches._repo_branch_cache, {})

    def test_a_cached_unfiltered_list_is_never_served_as_a_search_result(self):
        entry = self._poison()
        body = self._search('feat', _Graph(names=['feat/nav']))
        self.assertEqual(body['branches'], ['feat/nav'])
        self.assertEqual(repo_branches._repo_branch_cache[self.project.id], entry)

    def test_the_same_search_asks_github_every_time_it_is_typed(self):
        first = self._search('feat', _Graph(names=['feat/nav']))
        second = self._search('feat', _Graph(names=['feat/nav', 'feat/login']))
        self.assertEqual((len(first['branches']), len(second['branches'])), (1, 2))


class TheLengthCapTests(_FilterBase):
    """The one guard left on `q`, and the only one that is a fact rather than an opinion:
    nothing longer than a branch name can sit inside one."""

    def test_a_query_longer_than_a_branch_name_is_refused_without_a_call(self):
        with self._graphql(_Graph(names=[])) as post:
            with patch.object(repo_branches.requests, 'get') as get:
                resp = self._get(q='a' * (BRANCH_MAX_LEN + 1))
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn('branch', resp.json()['detail'].lower())
        post.assert_not_called()
        get.assert_not_called()

    def test_a_query_exactly_at_the_cap_is_asked_about(self):
        with self._graphql(_Graph(names=[])) as post:
            self.assertEqual(self._get(q='a' * BRANCH_MAX_LEN).status_code, 200)
        self.assertEqual(post.call_count, 1)

    def test_the_opaque_404_still_comes_first(self):
        """An unreachable origin must not answer differently because `q` was also junk — the
        boundary refusal is byte-identical to its siblings' (R181) and stays that way."""
        resp = self._get('https://nobody.example.com', q='a' * 500)
        self.assertEqual(resp.status_code, 404, resp.content)
        self.assertEqual(resp.content, self._get('https://nobody.example.com').content)


class UnfilteredPathTests(_FilterBase):
    """`q=''` is the old route, unchanged and still on REST. It is cached, and that cache is
    shared with the create-stream picker, so moving it was explicitly out of scope."""

    def test_an_empty_q_uses_the_rest_list_and_never_graphql(self):
        with self._graphql(_Graph(names=['feat/nav'])) as post:
            with self._github(_Page(names=['main'])) as get:
                self.assertEqual(self._get(q='').status_code, 200)
        self.assertIn('/repos/acme/web-app/branches', get.call_args[0][0])
        post.assert_not_called()

    def test_an_absent_q_is_the_branches_list_with_the_target_prepended(self):
        with self._github(_Page(names=['main'])):
            body = self._get().json()
        self.assertEqual(
            body,
            {
                'branches': ['develop', 'main'],
                'default_branch': 'develop',
                'truncated': False,
                'query': '',
                'match': 'all',
                # 0 is the ABSENCE of a count, not a claim that the repo is empty: a capped
                # REST list cannot know how many branches it did not fetch. Only a search
                # reply carries a real one, and `match` is what says which this is.
                'total': 0,
            },
        )

    def test_an_empty_q_is_the_same_answer_as_no_q_at_all(self):
        with self._github(_Page(names=['main'])):
            explicit = self._get(q='').content
        with self._github(_Page(names=['main'])):
            absent = self._get().content
        self.assertEqual(explicit, absent)

    def test_the_unfiltered_path_still_writes_the_cache_the_streams_picker_reads(self):
        """Deliberate, and documented on the route: the create-stream picker benefits. Only
        the SEARCH path is barred from it."""
        with self._github(_Page(names=['main'])):
            self._get()
        self.assertEqual(repo_branches._repo_branch_cache[self.project.id][1].names, ['main'])


class SearchShapeTests(_FilterBase):
    """What the panel reads off a search reply."""

    def test_the_query_is_echoed_and_the_match_says_substring(self):
        body = self._search('side-filt', _Graph(names=['feat/branch-picker-side-filter']))
        self.assertEqual(body['query'], 'side-filt')
        # 'prefix' is gone. The panel's local filter and the server now answer the SAME
        # question, so a reply is drawn as the authoritative version of the same list — and
        # a panel that still expected 'prefix' must fail loudly rather than draw a union of
        # two different questions.
        self.assertEqual(body['match'], 'substring')

    def test_a_mid_name_match_is_a_real_answer_and_not_dropped(self):
        """The live probe that started this change: `side-filt` matches
        `feat/branch-picker-server-side-filter` mid-name. v1 re-checked every name with
        `startswith` and would have deleted this row on arrival."""
        body = self._search('side-filt', _Graph(names=['feat/branch-picker-server-side-filter']))
        self.assertEqual(body['branches'], ['feat/branch-picker-server-side-filter'])

    def test_a_case_insensitive_hit_survives_the_trip_home(self):
        """`PICKER` matches `feat/branch-picker` at GitHub. Nothing here may re-filter it: a
        second, stricter opinion about matching is how a search loses rows it found."""
        body = self._search('PICKER', _Graph(names=['feat/branch-picker']))
        self.assertEqual(body['branches'], ['feat/branch-picker'])

    def test_the_default_branch_is_not_prepended_to_a_search_reply(self):
        """`develop` does not contain `feat`. A row in a search reply that does not match
        what was asked is a control that opens the PR against the wrong branch."""
        body = self._search('feat', _Graph(names=['feat/nav']))
        self.assertEqual(body['branches'], ['feat/nav'])
        self.assertEqual(body['default_branch'], 'develop')

    def test_a_default_branch_that_does_match_arrives_from_github_alone(self):
        body = self._search('dev', _Graph(names=['develop']))
        self.assertEqual(body['branches'], ['develop'])

    def test_a_node_without_a_name_is_skipped_rather_than_offered(self):
        """A row this fetcher cannot NAME is a row it must not put in a picker, where every
        row is a control that stamps `branch_source: 'user_selected'`."""
        body = self._search(
            'feat',
            _Graph(
                body={
                    'data': {
                        'repository': {
                            'refs': {
                                'totalCount': 2,
                                'nodes': [{'name': 'feat/nav'}, {}],
                            }
                        }
                    }
                }
            ),
        )
        self.assertEqual(body['branches'], ['feat/nav'])


class SearchBoundaryTests(_FilterBase):
    """The tenant boundary does not soften because a search was asked for."""

    def test_a_soft_deleted_projects_claim_is_404_even_with_a_query(self):
        Project.objects.filter(pk=self.project.pk).update(deleted_at=timezone.now())
        with self._graphql(_Graph(names=['feat/nav'])) as post:
            resp = self._get(q='feat')
        self.assertEqual(resp.status_code, 404, resp.content)
        post.assert_not_called()

    def test_another_workspaces_claim_never_reaches_github(self):
        with self._graphql(_Graph(names=['feat/nav'])) as post:
            resp = self._get('https://nobody.example.com', q='feat')
        self.assertEqual(resp.status_code, 404, resp.content)
        post.assert_not_called()

    def test_a_search_with_no_token_never_reaches_github(self):
        with self._graphql(_Graph(names=['feat/nav'])) as post:
            resp = self.client.get(BRANCHES_URL, {'origin': ORIGIN, 'q': 'feat'})
        self.assertEqual(resp.status_code, 401)
        post.assert_not_called()
