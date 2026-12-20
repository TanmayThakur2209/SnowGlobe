# syntax=docker/dockerfile:1.7
# CUDA runtime for PyCOLMAP's CUDA 12 wheel; the Batch GPU AMI supplies NVIDIA drivers.
FROM nvidia/cuda:12.8.1-runtime-ubuntu24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 BRUSH_EXE=/opt/brush/brush_app \
    SNOWGLOBE_DATA=/work/data SNOWGLOBE_BUCKET="" AWS_EC2_METADATA_DISABLED=false \
    WGPU_BACKEND=vulkan NVIDIA_DRIVER_CAPABILITIES=compute,utility,graphics
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3.12 python3.12-venv python3-pip ffmpeg libgl1 libglib2.0-0 libsm6 \
    libvulkan1 vulkan-tools ca-certificates xz-utils && \
    rm -rf /var/lib/apt/lists/*
WORKDIR /opt/snowglobe
COPY infra/reconstruction/requirements-cloud.txt ./requirements-cloud.txt
RUN python3.12 -m pip install --break-system-packages -r requirements-cloud.txt
RUN python3.12 -c "import cv2, imageio_ffmpeg, numpy, pycolmap, pillow_heif; print('PyCOLMAP', pycolmap.Device.cpu, 'OpenCV', cv2.__version__, 'NumPy', numpy.__version__)" && \
    ffmpeg -version >/dev/null && ffprobe -version >/dev/null
# Fetch the pinned release separately; BuildKit receives only the verified asset as a named context.
COPY --from=brush-source /brush.tar.xz /tmp/brush.tar.xz
RUN mkdir -p /opt/brush && \
    echo '4f0f9a8785d1951c62df26aae247c02c5bba32b00f40b06df4e1c9b867399e20  /tmp/brush.tar.xz' | sha256sum -c - && \
    tar -xJf /tmp/brush.tar.xz -C /opt/brush --strip-components=1 && \
    chmod +x /opt/brush/brush_app && rm /tmp/brush.tar.xz && \
    ldd /opt/brush/brush_app >/tmp/brush-libs.txt && ! grep -q 'not found' /tmp/brush-libs.txt && \
    /opt/brush/brush_app --help >/tmp/brush-help.txt && \
    for option in --total-steps --max-resolution --sh-degree --max-splats --growth-stop-iter --export-every --export-path --export-name; do grep -q -- "$option" /tmp/brush-help.txt || exit 1; done
COPY backend ./backend
COPY geometry.py export_cameras.py snow.py .
COPY infra/cloud_worker.py ./cloud_worker.py
RUN mkdir -p /work/data /home/snow && chown -R 1000:1000 /work /home/snow
ENV HOME=/home/snow
RUN python3.12 -c "import cloud_worker; from backend import worker; print('Worker imports OK')"
ENTRYPOINT ["python3.12", "/opt/snowglobe/cloud_worker.py"]
