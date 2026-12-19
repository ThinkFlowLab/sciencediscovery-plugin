"""The engine's temporary files are gone by the time the reader opens."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from package.plugins.research import experiment, programs
from package.plugins.research.sciencediscovery_evolve.candidates import CandidateStore


class ProgramArchive(unittest.TestCase):
    def test_invalid_code_survives_without_becoming_a_score_or_a_tool_output(self):
        code = "def f():\n    raise ValueError('run-only-source')"
        with tempfile.TemporaryDirectory() as tmp:
            store = CandidateStore(Path(tmp))
            digest = store.put("one", code)
            events = [dict(event=dict(type="expanded", nodeIndex=i, parentIndex=0,
                                     codeHash=digest, valid=i == 1)) for i in (1, 2)]
            archive = programs.unscored_sources(events, {1: {}}, store, "one")
            missing = programs.unscored_sources(events, {1: {}}, store, "other")
            self.assertNotIn("text", missing[0])
        self.assertEqual([n["text"] for n in archive], [code])
        result = experiment.search_summary(dict(unscoredSources=archive, attempts=2))
        self.assertEqual(result, dict(attempts=2, unscoredIndices=[2]))

    def test_corrupt_or_malformed_hash_never_selects_other_code(self):
        store = Mock()
        store.get.return_value = "untrusted"
        events = [dict(event=dict(type="expanded", nodeIndex=1, codeHash=value))
                  for value in ("../other", None, "sha256:"+"a"*64)]
        archive = programs.unscored_sources(events, {}, store, "one")
        self.assertEqual(len(archive), 1)
        self.assertNotIn("text", archive[0])
        store.get.assert_called_once_with("one", "sha256:"+"a"*64)
