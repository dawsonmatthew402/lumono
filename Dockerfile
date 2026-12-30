FROM python:3.12-slim

ARG VERSION=0.1.1-preview

LABEL org.opencontainers.image.title="Lumono" \
      org.opencontainers.image.description="Lumono self-hosted interpreter and pure-Python developer tooling" \
      org.opencontainers.image.source="https://github.com/dawsonmatthew402/lumono" \
      org.opencontainers.image.url="https://github.com/dawsonmatthew402/lumono" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.licenses="LicenseRef-MITNC-1.0"

WORKDIR /opt/lumono

COPY lumono_interp.py lumono_self.lum lumono_fmt.py lumono_diag.py lumono_doc.py lumono_build.py lumono_test.py lumono_obj.py ./
COPY hello_world.lum selfhost_demo.lum README.md LICENSE DISCLAIMER.md THIRD_PARTY_NOTICES.md ACKNOWLEDGMENTS.txt ./
COPY lib ./lib
COPY examples ./examples

RUN printf '#!/bin/sh\nexec python3 /opt/lumono/lumono_interp.py /opt/lumono/lumono_self.lum "$@"\n' > /usr/local/bin/lumono \
    && chmod +x /usr/local/bin/lumono

ENTRYPOINT ["lumono"]
CMD ["/opt/lumono/selfhost_demo.lum"]
