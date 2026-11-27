PhotoLibrary 安装说明（Windows，无需管理员）

一、安装
1. 解压整个安装包（保持 PhotoLibrary 文件夹与 install.ps1 在同一层）。
2. 双击 PhotoLibrary-Setup.cmd。
3. 安装完成后，从开始菜单或桌面双击 PhotoLibrary 启动。
4. 首次启动会显示欢迎向导：选择照片文件夹 → 自动扫描、生成预览图、归组（可选按拍摄日期整理）。

二、安装位置
- 程序：%LOCALAPPDATA%\Programs\PhotoLibrary
- 数据：%LOCALAPPDATA%\PhotoLibrary\data（数据库、缩略图、备份）
- 升级：重新运行新版安装包即可，数据目录不会被覆盖。
- 卸载：Windows「应用和功能」里卸载，或运行程序目录下的 uninstall.ps1；默认保留照片库数据。

三、自定义安装目录（可选）
powershell -ExecutionPolicy Bypass -File install.ps1 -InstallDir "D:\Apps\PhotoLibrary" -DataDir "E:\PhotoLibraryData"
