=====================================
h2: Pure-Python HTTP/2 Protocol Stack
=====================================

.. container:: align-center

  |ci| |docs| |pypi|

  .. image:: https://raw.github.com/python-hyper/documentation/master/source/logo/hyper-black-bg-white.png
    :alt: project logo - python-hyper
    :align: center
    :height: 100px

.. |ci| image:: https://github.com/python-hyper/h2/workflows/CI/badge.svg
  :target: https://github.com/python-hyper/h2/actions
  :alt: Build Status
.. |docs| image:: https://readthedocs.org/projects/h2/badge/?version=stable
  :target: https://python-hyper.org/projects/h2/
  :alt: Documentation Status
.. |pypi| image:: https://img.shields.io/pypi/v/h2
  :target: https://pypi.org/project/h2/
  :alt: PyPI Version

This library contains a pure-Python implementation of a HTTP/2 protocol stack.
It's written from the ground up to be embeddable in whatever program you choose
to use: HTTP/2 client or server software, ensuring that you can speak HTTP/2
regardless of your programming paradigm.

The primary references are:

* `RFC 7540`_ - Hypertext Transfer Protocol Version 2

  - initial HTTP/2 specification, now obsoleted by RFC 9113

* `RFC 9113`_ - HTTP/2

  - updated version of RFC 7540, obsoleting it
  - frame and settings parsing implemented by `python-hyper/hyperframe`_

* `RFC 7541`_ - HPACK: Header Compression for HTTP/2

  - encoding and decoding implemented by `python-hyper/hpack`_

* `RFC 8441`_ - Bootstrapping WebSockets with HTTP/2

  - only providing necessary protocol primitives (no built-in WebSockets upgrade)
  - supporting *SETTINGS_ENABLE_CONNECT_PROTOCOL SETTINGS Parameter*
  - supporting *Extended CONNECT Method*

.. _RFC 7540: https://datatracker.ietf.org/doc/html/rfc7540
.. _RFC 7541: https://datatracker.ietf.org/doc/html/rfc7541
.. _RFC 8441: https://datatracker.ietf.org/doc/html/rfc8441
.. _RFC 9113: https://datatracker.ietf.org/doc/html/rfc9113

You install it like this:

.. code-block:: shell

    pip install h2

You use it like this:

.. code-block:: python

    import h2
    import socket

    socket = socket.create_connection(...)
    ... # ensure TLS, ALPN, etc.

    c = h2.connection.H2Connection()
    c.initiate_connection()
    socket.sendall(c.data_to_send())

    headers = [
        (':method', 'POST'),
        (':path', '/reqinfo'),
        (':authority', 'example.com'),
        (':scheme', 'https'),
    ]
    c.send_headers(stream_id=1, headers=headers, end_stream=True)
    conn.send_data(stream_id, b"payload")
    socket.sendall(c.data_to_send())

    incoming_data = socket.recv(65536)
    events = conn.receive_data(incoming_data)
    for event in events:
      print(event)
      ... # process the events

You can find full `client and server examples in the documentation`_.

.. _client and server examples in the documentation: https://python-hyper.org/projects/h2/en/stable/examples.html

This library builds on top of the HTTP/2 parsing layer provided by
`python-hyper/hyperframe`_ and the HPACK header encoding provided by
`python-hyper/hpack`_.

This library does not provide a network layer, or any rules about concurrency,
flow control, or higher-level HTTP client/server semantics. Instead, it's a
purely in-memory solution, defined in terms of HTTP semantics, and
HTTP/2-specific data actions, frames, and settings. This is one building block
of a full Python HTTP implementation.

Documentation
=============

Documentation is available at: https://python-hyper.org/projects/h2/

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

This library is made available under the MIT License. For more details, see the
``LICENSE`` file in the repository.

Authors
=======

This library was created by Cory Benfield, is actively maintained by the
`python-hyper`_ team, with contributions from others.

.. _`python-hyper`: https://github.com/python-hyper
.. _`python-hyper/h2`: https://github.com/python-hyper/h2
.. _`python-hyper/hyperframe`: https://github.com/python-hyper/hyperframe
.. _`python-hyper/hpack`: https://github.com/python-hyper/hpack
