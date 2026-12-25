import pickle

from packaging.requirements import Requirement


def test_pickling_keeps_the_choice_of_prereleases():
    requirement = Requirement("shop>=1.0")
    requirement.specifier.prereleases = True

    assert pickle.loads(pickle.dumps(requirement)).specifier.prereleases is True
