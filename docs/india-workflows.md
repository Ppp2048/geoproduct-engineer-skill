# India field checks

These review commands use local files and an operator-controlled graph.
The main geocoding and routing APIs retain their global defaults. Treat
all source and model outputs as candidates.

## Addresses and government data

Use country code `in` for a targeted Nominatim lookup when appropriate.
Preserve the original local spelling, postal code and geographic precision.
One public Gateway of India lookup returned Mumbai, IN and PIN 400021.
That is a provider observation. It does not establish the delivery PIN.
Credit [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
and follow the [service policy](https://operations.osmfoundation.org/policies/nominatim/).

Obtain a permitted UTF-8 CSV snapshot of the [Indian government PIN
directory](https://www.data.gov.in/resource/all-india-pincode-directory-till-last-month).
Verify publisher, licence, vintage and retrieval digest before use. The
catalogue published the expected columns for resource
`5c2f62fe-5afa-4119-a499-fec9d604d5bd`. The direct CSV returned HTTP 403
during this review. Local tests use synthetic rows with the published headers.

```sh
uv run geoproduct --help
uv run python -m geoproduct.providers.india_post directory.csv 400001
```

The command expects OfficeName, Pincode, District, StateName, Latitude
and Longitude (case insensitive). It keeps all matching offices and row
references. Blank, invalid or implausible coordinates remain unresolved.
The broad screening box is not a territorial boundary. Do not use a postal
office as a street address or a delivery guarantee. Limits are 64 MiB,
300,000 data rows and 250 matches. No dataset is automatically registered.

## Routing and traffic

Follow the [loopback graph setup](live-checks.md#reproduce-the-valhalla-comparison)
with the [Mumbai extract](https://download.bbbike.org/osm/bbbike/Bombay/Bombay.osm.pbf).
Credit OpenStreetMap contributors via BBBike, ODbL 1.0. The December 26,
2026 file tested here had SHA-256
`be97d004150db518650c2244325cbee07e4f2ea6ca4105a60f423b5c303dbfff`.
Configure the actual graph digest, licence and attribution. The local
Valhalla auto service receives endpoints and incident exclusion polygons.

```sh
uv run python -m geoproduct.providers.traffic_snapshot examples/mumbai-incident.geojson --start 72.827 18.924 --end 72.8272 18.932 --as-of 2026-12-30T12:05:00+05:30
```

On the Mumbai graph the baseline was 1,655 m, with a 1,886 m alternative
around a **simulated** obstruction. No observed travel time was used.
Another endpoint pair (72.8347,18.922) to (72.8353,18.9398) returned
25,733 m despite about 2 km straight-line separation. Review snapping,
one-way restrictions and connectivity before trusting a result. A route
over both 1 km and four times straight-line distance is flagged for review,
never silently adjusted.

For other cities use the same file contract, local graph and rights checks.
The input is a WGS84 FeatureCollection with a source label, non-wrapping
bbox at most five degrees wide and high, offset-aware captured_at, unique
point IDs, active status and offset-aware reported_at. The capture and
reports must be within one hour of the analysis time. Omit --as-of to use
current UTC. Limits are 1 MB and 500 points. Collect only authorized public
events. Route coverage and reported status cannot prove a road is open.
No live Indian traffic feed or traffic-delay calibration was verified.

## Regional printed text

Install the optional PDF review extra and obtain trusted language files
from [Tesseract](https://github.com/tesseract-ocr/tessdata_fast). Place
eng.traineddata and hin.traineddata together for this example.

```sh
uv run --all-packages --extra pdf-review python -m geoproduct.pdf_review page.pdf --page 1 --tessdata models --language eng+hin
```

One synthetic Noto Sans Devanagari page with Mumbai, Maharashtra, India in
Devanagari followed by 400001 matched exactly with English first. Hindi
alone misread the last digit. Hindi first with English also made errors.
The output records the ordered languages and each model hash. Review the
source even when confidence is high. Other listed language models have
not been validated here. The default remains English. Regional OCR is
limited to single-page printed text. Scanned grids and handwriting use
their existing separate workflows.
