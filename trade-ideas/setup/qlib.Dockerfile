# CPU image RD-Agent uses to run qlib. Same qlib commit as RD-Agent's own Dockerfile, without the GPU base image.
FROM python:3.10
WORKDIR /workspace
RUN git clone https://github.com/microsoft/qlib.git
WORKDIR /workspace/qlib
RUN git fetch && git reset 2fb9380b342556ddb50a4b24e4fe8655d548b2b8 --hard
RUN python -m pip install --no-cache-dir --upgrade cython
RUN python -m pip install --no-cache-dir -e .
RUN python -m pip install --no-cache-dir catboost xgboost tables
# the newest mlflow refuses qlib's file-based run store; use the version qlib is tested with here
RUN python -m pip install --no-cache-dir mlflow==3.12.2
