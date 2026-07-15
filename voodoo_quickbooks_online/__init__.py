"""Adapt QuickBooks Online events into clear Voodoo Robotics actions.

The package is deliberately split into approachable pieces.  ``app`` wires the
HTTP service together, ``rules`` and ``transactions`` contain customer-friendly
mapping behavior, ``item_map`` resolves products to physical targets, and the
``qbo_*`` modules isolate Intuit-specific API details.  Most customer changes
belong in the YAML/CSV configuration; these modules are available when a site
needs a deeper but still localized adaptation.
"""

__version__ = "1.0.0"
