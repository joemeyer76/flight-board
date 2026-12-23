BOLD-INK FLIGHT TRACKER ART
116 airline-painted images, 33 unbranded airliner fallbacks, 96 civilian types, 22 unarmed military aircraft.

The December 2026 expansion added 118 original illustrations made with the built-in image generator. Each addition has an entry in manifest.json.

Each 439px-wide RGBA PNG includes a model nameplate. The flight card and In the Air hide it when the screen displays the model name and keep it when the screen has only a type code.

HOW TO PICK THE ART
1. If a reliable source or locally verified override identifies an exact paint scheme by registration or Mode S address, use that asset and check that the type still matches. Repaints, leases and reassignments can change this association.
2. Otherwise use the aircraft type and confirmed painted airline (not ticketing brand or merely the operating certificate). The key is TYPE|AIRLINE|standard; examples: A21N|DAL|standard and A21N|JBU|standard. Use a callsign prefix only if you can verify that it implies the paint for that flight; a regional callsign cannot distinguish all partner brands.
3. For no matched paint under that type use type_default[TYPE], if present. If there is no fallback, leave the picture blank or show your generic placeholder. Never use a different airline's image as fallback.

The asset index uses ICAO type designators and three-letter airline codes for the painted brand. The same type code may include subvariants; a verified registration record is needed for a distinct subtype such as an LR/XLR where the feed doesn't distinguish it. In adsb.lol, t is type designator, flight is callsign, r is registration and hex is transponder address. Do not confuse the ADS-B message 'type' field with the airframe type. Carrier/type artwork is brand-level, not a guarantee of the exact paint. Some fleets use multiple individual schemes, for example Frontier animal tails and ANA A380 Flying Honu colors. The feed and artwork key are not proof of paint, and registration overrides, when present, include a source and should be rechecked if a plane is repainted. Spirit illustrations are historical only (the airline ceased passenger operations May 2, 2026), not live lookups. Regional art for American Eagle and United Express represents paint only, not every aircraft flown by a particular contractor.

Art is illustrative, not endorsed by any carrier. Coverage is the assets in manifest.json, not a claim of every operational, historical, special or tail-specific livery.

References
https://www.icao.int/operational-safety/doc-8643-aircraft-type-designators
https://www.icao.int/operational-safety/Designators-and-indicators
https://www.adsb.lol/docs/ads-b-glossary
https://www.spiritrestructuring.com/
