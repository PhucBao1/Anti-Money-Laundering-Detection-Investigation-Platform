# The container the nightly embedding refresh runs in.
#
# CPU torch, not CUDA. The convolutions run once a night over 2.07M nodes — a few minutes of
# matrix multiply — and the CUDA wheel is ~2.5 GB of driver payload to save some of that. The
# GPU belongs to training, which happens weekly and elsewhere.
#
# And this is NOT the serving image. model_serving reimplements the head in numpy precisely so
# that it never has to carry torch: the scoring path is 4 ms of arithmetic and has no business
# shipping a 700 MB dependency to do it. Two images, because they have two jobs.
FROM python:3.10-slim

WORKDIR /opt/workspace

RUN pip install --no-cache-dir \
        torch==2.2.2 --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir \
        numpy==1.26.4 \
        pandas==2.2.2 \
        pyarrow==16.1.0 \
        scikit-learn==1.6.1 \
        redis==5.0.4

# The code is bind-mounted read-only by the DAG (ml/, libs/, pipelines/), so nothing is COPY'd in.
# That keeps the image stable across code changes — this platform has already served a stale
# model for a day because an image was older than the code that was supposed to be in it.
ENV PYTHONPATH=/opt/workspace:/opt/workspace/libs/fincrime_core/src \
    PYTHONUNBUFFERED=1

# No CMD. Every task in the DAG passes its own command, and a default here would be a fourth
# way to run this thing that nobody tests.
