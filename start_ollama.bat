@echo off
setlocal
chcp 65001 >nul

where ollama >nul 2>&1
if errorlevel 1 (
    echo Loi: Chua tim thay lenh ollama trong PATH. Hay cai dat Ollama cho Windows truoc.
    pause
    exit /b 1
)

set "CUDA_VISIBLE_DEVICES="
if not defined OLLAMA_HOST set "OLLAMA_HOST=127.0.0.1:11434"
set "OLLAMA_NUM_PARALLEL=1"
if not defined OMP_NUM_THREADS set "OMP_NUM_THREADS=4"
if not defined OPENBLAS_NUM_THREADS set "OPENBLAS_NUM_THREADS=4"

echo Khoi chay Ollama THUAN CPU (OLLAMA_NUM_PARALLEL=%OLLAMA_NUM_PARALLEL%, OMP_NUM_THREADS=%OMP_NUM_THREADS%) tai http://%OLLAMA_HOST%
ollama serve
