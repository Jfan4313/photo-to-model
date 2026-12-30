# Photo to Model · 照片转三维模型

从一组有重叠的航拍照片生成带纹理的三维网格。可在浏览器中旋转模型、对照原片检查屋面、按日期和时间查看阴影，或下载 GLB 和 PLY。当前源码版本为 0.8.8。

## 本地运行

需要 Linux、Python 3.11、PROJ 的 `cs2cs`、Node.js 和 npm。计算端使用 PyCOLMAP、OpenCV、NumPy 和 SciPy。建议在项目根目录运行以下命令。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
npm install
npm run build
python server.py
```

在第二个终端进入同一目录，启动建模队列。

```sh
. .venv/bin/activate
python runs.py
```

打开 [本机工作台](http://127.0.0.1:18488/)。服务默认只监听本机回环地址。两端使用同一组目录设置。

- 在“项目总览”点“新建任务”，选择本机照片或文件夹。也可把照片放入 `photos/` 的子目录，直接从服务端选图。
- 每组至少 8 张同一相机、同一尺寸、带 GPS 和高度信息的 JPEG。照片之间需要有足够重叠。
- 选择五档精度中的一档，确认后开始计算。可在任务页查看进度，完成后在“重建成果”中打开模型。普通任务使用 2K 贴图。
- 自定义服务端照片目录用 `TWIN_LIBRARY`，自定义工作目录用 `PHOTO_MODEL_DATA`。默认工作目录为 `data/`，其中 `imports/` 存放导入数据，`scenes/` 存放各次成果。照片、模型和运行数据留在本机。

## 重建与复核

[重建说明](reconstruction/README.md)介绍命令行和参数。常规队列会校验原片清单、解算相机、生成点云，再构建网格和贴图。[屋面处理](reconstruction/roof_detail.py)按观测支持度拟合局部坡面，[覆盖分析](reconstruction/coverage.py)处理高差和边缘连接。

[动态阴影](shadow/scene.mjs)基于模型定位和可见网格计算。遮挡结果受重建覆盖范围影响，尺寸和现场遮挡需另行复核。

## Windows 计算端

包含本机选图、设备配对、硬件检测和原生计算端源码。使用 Go 1.25 和已安装的前端依赖构建。

```sh
PATH="$PWD/node_modules/.bin:$PATH" sh compute/build.sh
```

构建文件位于 `compute/PhotoModel-Worker.exe`。使用前需另行准备 `native.zip` 和 `cuda.zip`，存入服务端工作目录并核对 [校验值](compute/nativehash.go)。[打包脚本](native/pack.py)接受依赖目录和输出目录，重新打包后需重新构建计算端。此源码仓库不含运行库、安装包或项目数据。默认配置用于同一台电脑上的服务和计算端。

## 检查

```sh
python -m unittest test_imports test_library
python -m unittest discover -s reconstruction
node --test solar.test.mjs review-math.test.mjs shadow/scene.test.mjs
go -C compute test ./...
```

Go 测试在计算端构建后执行。浏览器使用的第三方组件许可见 [Three.js](public/three-LICENSE.txt) 和 [Draco](public/draco-LICENSE.txt)。
