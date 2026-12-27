=========================
h2: HTTP/2 Protocol Stack
=========================

.. image:: https://github.com/python-hyper/h2/workflows/CI/badge.svg
    :target: https://github.com/python-hyper/h2/actions
    :alt: Build Status
.. image:: https://readthedocs.org/projects/h2/badge/?version=latest
    :target: https://python-hyper.org/projects/h2/
    :alt: Documentation Status

.. image:: https://raw.github.com/python-hyper/documentation/master/source/logo/hyper-black-bg-white.png

This repository contains a pure-Python implementation of a HTTP/2 protocol
stack. It's written from the ground up to be embeddable in whatever program you
choose to use, ensuring that you can speak HTTP/2 regardless of your
programming paradigm.

You use it like this:

.. code-block:: python

    import h2.connection
    import h2.config

    config = h2.config.H2Configuration()
    conn = h2.connection.H2Connection(config=config)
    conn.send_headers(stream_id=stream_id, headers=headers)
    conn.send_data(stream_id, data)
    socket.sendall(conn.data_to_send())
    events = conn.receive_data(socket_data)

This repository does not provide a parsing layer, a network layer, or any rules
about concurrency. Instead, it's a purely in-memory solution, defined in terms
of data actions and HTTP/2 frames. This is one building block of a full Python
HTTP implementation.

The primary references are:

* `RFC 7540`_ - Hypertext Transfer Protocol Version 2

  - initial HTTP/2 specification, now obsoleted by RFC 9113

* `RFC 9113`_ - HTTP/2

  - updated version of RFC 7540, obsoleting it

* `RFC 7541`_ - HPACK: Header Compression for HTTP/2

  - implemented by `python-hyper/hpack`_ library, used as dependency

.. _RFC 7540: https://datatracker.ietf.org/doc/html/rfc7540
.. _RFC 7541: https://datatracker.ietf.org/doc/html/rfc7541
.. _RFC 9113: https://datatracker.ietf.org/doc/html/rfc9113

Documentation
=============

Documentation is available at https://python-hyper.org/projects/h2/ .

Contributing
============

We welcome contributions from anyone! Unlike many other projects we are happy to
accept cosmetic contributions and small contributions, in addition to large
feature requests and changes.

Before you contribute (either by opening an issue or filing a pull request),
please `read the contribution guidelines`_.

.. _read the contribution guidelines: https://python-hyper.org/en/latest/contributing.html

License
=======

``h2`` is made available under the MIT License. For more details, see the
``LICENSE`` file in the repository.

Authors
=======

``h2`` was created by Cory Benfield, is actively maintained by the
`python-hyper`_ team, with contributions from others.

.. _`python-hyper`: https://github.com/python-hyper
.. _`python-hyper/h2`: https://github.com/python-hyper/h2
.. _`python-hyper/hpack`: https://github.com/python-hyper/hpack
