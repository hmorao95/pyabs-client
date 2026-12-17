API reference
=============

Every name below is also importable from :mod:`pyabs` itself.

Client (``pyabs.client``, ``pyabs.models``)
-------------------------------------------

.. autoclass:: pyabs.client.ABS
   :members:
   :undoc-members:
   :show-inheritance:
   :exclude-members: distribution, project_url, default_base_url,
      default_timeout, rate_limit, default_rate, throttle_key, retry_policy,
      logger, error_class, key_env, key_params, key_header, key_required,
      missing_key_message, response_encoding, default_cache_ttl,
      force_user_agent

.. autoclass:: pyabs.models.Availability

Keys and periods (``pyabs.keys``, ``pyabs.periods``)
----------------------------------------------------

.. autofunction:: pyabs.keys.build_key

.. autofunction:: pyabs.periods.parse_period

.. data:: pyabs.keys.KeySpec

   What a ``key`` argument accepts: a key string such as ``1.10001.10.50+1.Q``
   (an empty part is a wildcard, ``+`` joins alternatives), a mapping of
   dimension ids to a code, a ``+``-joined string, a list of codes or ``None``
   (wildcard), or ``None`` for every series of the dataflow.

Errors (``pyabs.exceptions``)
-----------------------------

.. autoclass:: pyabs.exceptions.ABSError

.. autoclass:: pyabs.exceptions.QueryTooLargeError

.. autoclass:: pyabs.exceptions.BlockedError

Constants (``pyabs.client``, ``pyabs.keys``)
--------------------------------------------

.. data:: pyabs.client.BASE_URL

   Root of the ABS Data API, ``https://data.api.abs.gov.au/rest``.

.. data:: pyabs.client.ABS_LIMIT

   The request limit every client keeps to: one request a second. The ABS
   publishes no rate; this is a conservative choice. A client built with a
   faster ``requests_per_second`` raises ``pyabs.exceptions.RateLimitError``.

.. data:: pyabs.keys.MAX_KEY_LENGTH

   The longest key the API accepts, 5,000 characters; longer keys are
   refused before sending.

Command line (``pyabs.cli``)
----------------------------

.. autofunction:: pyabs.cli.main

.. autofunction:: pyabs.cli.cli
