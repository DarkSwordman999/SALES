"""Rebuild from the CC BY 4.0 V1 archive described in docs/history.md."""

import csv, gzip, hashlib, io, sys, zipfile
from pathlib import Path

SOURCE_SHA = "da4763939baed1f46bfca7e893f9512a0294544494b1e794e5b8f2c59efbd2a1"
FIELDS = ["Store", "Product No", "Transaction Date", "Sales Amount", "Is Return"]
FIXTURE = Path(__file__).with_name("retail.csv.gz")
if __name__ == "__main__":
    with zipfile.ZipFile(sys.argv[1]) as archive:
        raw = archive.read(
            "Retail Transactions and Stocks Data/retail_sales_ml_apl.csv"
        )
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA:
        raise ValueError("Unexpected Mendeley V1 file")
    output = io.StringIO()
    writer = csv.DictWriter(
        output, fieldnames=FIELDS, extrasaction="ignore", lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(csv.DictReader(io.StringIO(raw.decode("utf8"))))
    data = output.getvalue().encode()
    FIXTURE.write_bytes(gzip.compress(data, compresslevel=9, mtime=0))
    print(hashlib.sha256(data).hexdigest())
