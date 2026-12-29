# Y700 三代（TB321FU）装 macOS 27.3：无 Mac 路线

编译在 GitHub 的云端 Mac 上做，刷机用 Windows 笔记本加 WSL。源码来自
[Nothing1024/y700-gen3-macos](https://github.com/Nothing1024/y700-gen3-macos)，锁定在提交 `f78e8eb`。

**状态**：云端编译已成功。首次真机启动时内核能运行，但显卡没有启用，桌面没有出现；`tools/fix-gpu.py` 是针对它的修正，尚未在真机上验证。

只适用于 **TB321FU，16 GB + 512 GB，系统 ZUXOS 1.5.10.184**。其他容量、型号或系统版本不要照做。

## 阶段 A：不碰平板

1. 在“关于平板”核对型号、容量和系统版本。
2. GitHub 上新建一个**公开**仓库（公开仓库的标准云端 Mac 免费），上传本目录。
3. Actions → build → Run workflow，`mode` 选 `test`。它不需要平板上的任何文件，用来验证云端能不能编译。
4. 从联想官方服务器下载国行 1.5.10.184 完整包（6.8 GB）：
   <https://ota-cdn.lenovo.com/firmware/202629135222236-2821.zip>。它是固件来源，**不能**用于 9008 救砖。
5. 提取 24 个固件，必须显示 `24 of 24 firmware files match the manifest`：

   ```sh
   python -I tools/ota-extract.py ota.zip parts vendor modem bluetooth
   python -I tools/collect-firmware.py parts proprietary-files.txt vendor_blobs
   ```

6. 生成密钥并加密固件，在存放 `vendor_blobs` 的目录里运行：

   ```sh
   age-keygen -o key.txt
   tar -C vendor_blobs -cf - . | age -r "$(age-keygen -y key.txt)" -o firmware.tar.age
   ```

   `firmware.tar.age` 上传到仓库；`key.txt` 的内容存为仓库 Secret `AGE_KEY`。**`key.txt` 和未加密的固件绝不能上传。**
7. 再运行一次，`mode` 选 `full`。下载 `boot` 和全部 `system-*`，把各分段解压到同一目录后还原：

   ```sh
   sha256sum -c PARTS.sha256
   cat system.zst.age.* | age -d -i key.txt | zstd -d -o userdata-root.img
   age -d -i key.txt boot.tar.age | tar -xf -
   sha256sum userdata-root.img   # 必须等于 userdata-root.json 里的 image_sha256
   ```

**到这里镜像齐全、校验通过，才进入阶段 B。**

## 阶段 B：动平板（会清空安卓数据）

开始之前，另外准备好同版本的 9008 救砖包（`TB321FU_ZUX_1.5.10.184_Tool`）。

每一步都先看作者的 `docs/FIRST_TIME_INSTALL.md`，所有命令都带 `-s <序列号>`。

1. 导出个人数据，解锁 Bootloader，获取 Root。
2. 备份分区表、启动分区和 `persist`、`fsg`、`modemst1/2`、`devinfo`，复制到电脑以外再存一份。
3. 用 `plan-tb321fu-sda17-gpt.py --gib 150` 规划分区，在 WSL 里用 `pack-tb321fu-gpt-ramrec.py` 生成改分区镜像。
   - 先启动 `ramrec_check.img`，它只检查、不写入。
   - **不要使用 `diag` 模式**：名字像诊断，实际会写分区表。
   - 回滚镜像只在两份分区表都已改完时有效，写到一半中断不能靠它恢复。
4. 改完分区后，原来的安卓数据分区比新分区大，必须立刻进原厂 Recovery 恢复出厂设置，不要先进安卓。
   已知有人改完分区后平板意外进了安卓，之后恢复出厂设置才正常。这是全程风险最高的一步。
5. 先运行 `python tools/fix-writer.py <y700-gen3-macos 目录>` 修正写入脚本，再用 `stream-tb321fu-sda17-root.py`
   写入系统，先加 `--dry-run`。活动槽是 `_a` 时加 `--expected-slot _a`。
   150 GiB 分区的参数是 `--expected-start-512 672348160 --expected-size-512 314572800 --wipe-data`。
6. `fastboot boot` 启动一次 `*_initdata.img`，之后只用 `*_live.img`。这两条都是临时启动，不写启动分区。
7. 稳定使用一段时间后，再考虑作者的双系统启动菜单，它会改写启动分区。

永远不要：回锁 Bootloader、擦除 `misc`、把 macOS 镜像刷进 `recovery`、把 `*_initdata.img` 用于日常启动。
