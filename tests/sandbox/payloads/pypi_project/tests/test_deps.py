import six  # installed from PyPI through the allowlisting proxy


def test_dependency_installed():
    assert six.PY3
