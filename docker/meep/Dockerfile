FROM mambaorg/micromamba:1.5-jammy

USER root
RUN micromamba install -y -n base -c conda-forge \
    python=3.11 \
    "pymeep=*=nompi_*" \
    matplotlib \
    numpy \
    scipy \
    h5py \
    && micromamba clean --all --yes

ENV PATH="/opt/conda/bin:${PATH}"
WORKDIR /work
ENTRYPOINT ["/opt/conda/bin/python"]
