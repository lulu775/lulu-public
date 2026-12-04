# 启动器（桌面「启动露露.bat」）

桌面那个 `.bat` 只有 5 行，真正的逻辑在：

```
C:\Users\Lenovo\AppData\Local\lulu\launch.ps1
```

这里存一份副本，只为版本管理（改的时候两边一起改，生效的是 AppData 那份）。

## 它做了什么

1. 检查 `D:\AI大模型\自适应\2.1\server.py` 在不在；
2. **8765 上如果挂着旧实例（python 起的 server.py / main.py），先关掉它**——旧进程内存里是旧图，
   留着它说话会把新写的图覆盖回去；占用者不是她就拒绝启动，不乱杀；
3. 挑一个装了 `flask` + `jieba` 的 python（先试 PATH 里的 `python`，再试 `D:\Anaconda\python.exe`）；
4. `python server.py --port 8765`（自己开浏览器）；关掉窗口她就睡着，记忆都在磁盘上。

## 用法

- 双击桌面 `启动露露.bat` → 8765
- 想换端口：`启动露露.bat 9000`
- 项目挪了位置：改 `launch.ps1` 里的 `$HERE`

## 为什么不用一个 .bat 全装下

cmd 解析 UTF-8 批处理时，中文字节会把引号「吃掉」——实测命令行里带中文的
`powershell -Command "..."` 会被 cmd 当成自己的命令执行（报「此时不应有 $p=…」）。
所以：`.bat` 保持纯 ASCII，全部中文输出和逻辑放进 `.ps1`（PowerShell 读 UTF-8 需要 BOM，已加）。

## 重装

```powershell
New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\lulu" | Out-Null
Copy-Item "D:\AI大模型\自适应\2.1\launcher\launch.ps1" "$env:LOCALAPPDATA\lulu\launch.ps1" -Force
Copy-Item "D:\AI大模型\自适应\2.1\launcher\启动露露.bat" "$env:USERPROFILE\Desktop\启动露露.bat" -Force
```
