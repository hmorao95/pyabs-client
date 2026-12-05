API reference
=============

Client
------

.. autoclass:: pyabs.ABS
   :members:
   :undoc-members:
   :show-inheritance:

.. autoclass:: pyabs.Availability

Keys and periods
----------------

.. autofunction:: pyabs.build_key

.. autofunction:: pyabs.parse_period

.. data:: pyabs.KeySpec

   What a ``key`` argument accepts: a key string such as ``1.10001.10.50+1.Q``
   (an empty part is a wildcard, ``+`` joins alternatives), a mapping of
   dimension ids to a code, a ``+``-joined string, a list of codes or ``None``
   (wildcard), or ``None`` for every series of the dataflow.

Errors
------

.. autoclass:: pyabs.ABSError

.. autoclass:: pyabs.QueryTooLargeError

.. autoclass:: pyabs.BlockedError

Constants
---------

.. data:: pyabs.BASE_URL

   Root of the ABS Data API, ``https://data.api.abs.gov.au/rest``.

.. data:: pyabs.ABS_LIMIT

   The request limit every client keeps to: one request a second. The ABS
   publishes no rate; this is a conservative choice. A client built with a
   faster ``requests_per_second`` raises ``pyabs.RateLimitError``.

.. data:: pyabs.MAX_KEY_LENGTH

   The longest key the API accepts, 5,000 characters; longer keys are
   refused before sending.

Command line
------------

.. autofunction:: pyabs.main
