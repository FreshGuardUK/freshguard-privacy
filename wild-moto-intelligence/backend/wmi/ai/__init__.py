"""Optional AI enhancement layer — OFF by default.

Hard rules (enforced in :mod:`wmi.ai.guard` and by tests):

* Nothing in ``wmi.monitor`` / ``wmi.adapters`` / ``wmi.net`` imports this package,
  so scheduled and manual scans can never trigger a paid API call.
* Every AI operation requires: the global switch enabled, a configured key in
  the OS credential store, explicit per-operation approval, and remaining
  monthly budget for the estimated cost.
* Every call is logged to ``ai_usage`` with tokens, provider, model and cost
  (cost is always labelled as an estimate from the configured price table).
"""
