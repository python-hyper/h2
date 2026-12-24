# Configuration file for the Sphinx documentation builder.
#
# For the full list of built-in configuration values, see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

# -- Project information -----------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#project-information

import datetime

from h2 import __version__

# -- Project information -----------------------------------------------------

project = "hyper-h2"
copyright = f"2020-{datetime.datetime.now(datetime.UTC).year}, Cory Benfield and python-hyper contributors"
author = "Cory Benfield and python-hyper contributors"
release = __version__

# -- General configuration ---------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#general-configuration

extensions = [
    'sphinx.ext.autodoc',
    'sphinx.ext.intersphinx',
    'sphinx.ext.viewcode',
]

templates_path = ['_templates']
exclude_patterns = []

intersphinx_mapping = {
    'python': ('https://docs.python.org/3', None),
    'hyperframe': ('https://hyperframe.readthedocs.io/en/stable/', None),
    'hpack': ('https://hpack.readthedocs.io/en/stable/', None),
    'pyopenssl': ('https://pyopenssl.readthedocs.org/en/latest/', None),
}

# -- Options for HTML output -------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#options-for-html-output

html_theme = 'alabaster'
html_static_path = ['_static']

html_theme_options = {
    "github_user": "python-hyper",
    "github_repo": "hyper-h2",
    "page_width":  "auto",
}
