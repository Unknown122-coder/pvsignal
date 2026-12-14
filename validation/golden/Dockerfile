# R reference environment for the golden files. Built and run once; see run_golden.sh.
FROM rocker/r-ver:4.4.2
RUN R -q -e 'install.packages("openEBGM"); stopifnot(requireNamespace("openEBGM"))'
WORKDIR /work
ENTRYPOINT ["Rscript", "/work/make_golden.R", "/work"]
