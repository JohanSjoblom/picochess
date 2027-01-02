# Official opening explorer resource

Both Android editions use the same unmodified upstream `obooksrv/opening.data`.
The resource is distributed by PicoChess upstream as `openingdata.tar.gz` in the
[v4.2.0 release](https://github.com/JohanSjoblom/picochess/releases/tag/v4.2.0).

- Archive: https://github.com/JohanSjoblom/picochess/releases/download/v4.2.0/openingdata.tar.gz
- Archive SHA256: `498fc77d8aba7e56992f798cfc8cc375fe7f5b42d19634d7c77d8e38cbde891e`
- `opening.data`: 5,410,704 bytes, SHA256 `63b4bde236e1236a869ff5870562568fb4f4c2dd500165e581e1183ef2cdd908`.
- Corresponding originally tracked data: https://github.com/JohanSjoblom/picochess/blob/v4.1.9/obooksrv/opening.data (byte-identical to the release member).
- Upstream [GPLv3 license](https://github.com/JohanSjoblom/picochess/blob/v4.1.9/LICENSE) applies to the upstream repository-distributed work; the complete upstream license and corresponding source links are retained with the distributed source package. No modifications or personal PGN content are incorporated.

For a reproducible build, verify the release archive checksum, extract the one `opening.data` member into `obooksrv/`, then give its parent resource directory to `backend/stage_core.py --resource-dir`. Do not add the binary resource to the source repository.
