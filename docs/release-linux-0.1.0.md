# MyAI 0.1.0 · Ubuntu 22.04 x64

离线运行 Ornith 1.5 9B Q4_K_M，包含 OpenCode 1.18.18、llama.cpp b11418、CPU 和 CUDA 12.8 后端、Office Python 及四组示例数据。使用 NVIDIA GPU 需要兼容驱动，无需另装 CUDA Toolkit。

1. 下载全部 16 个发布附件到同一个目录（约 6.66 GB，不含 GitHub 自动生成的源码包）。保留模型分片和 Runtime 的原始文件名，不用手动解压 Runtime。
2. 在该目录执行 `sha256sum -c SHA256SUMS`，全部通过后执行 `bash ./MyAI-check-env.sh`。首次运行还需要解压空间。
3. 运行 `bash ./MyAI.sh`。默认优先打开浏览器；没有图形环境或 Web 服务启动失败时使用终端界面。关闭浏览器标签不会停止服务，在启动终端按 Ctrl+C 退出。
4. 试用示例时解压 `MyAI-Examples.zip`，选择对应工作区并按任务说明操作。可用 `bash ./MyAI-set-workspace.sh` 更换工作区。

CUDA 启动要求 glibc 2.35 及以上和至少 8 GiB **空闲**显存。显存不足或 CUDA 启动失败时会尝试 CPU。查看 `logs/` 下本次 `launcher.log` 中的 `backend` 和 `context_tokens` 确认实际配置。
