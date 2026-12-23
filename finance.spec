# PyInstaller 打包配置，用法见 README.md。只打包程序，不包含任何账目数据。
import os

# 打包时会导入 Matplotlib，不设置的话字体缓存会写到 ~/.matplotlib
os.environ["MPLCONFIGDIR"] = os.path.join(SPECPATH, ".cache", "matplotlib")

a = Analysis(
    ["main.py"],
    datas=[("app/ui/style.qss", "app/ui")],
    excludes=["tkinter", "pytest", "PIL.ImageTk", "IPython"],
)
# 这段自带脚本会在系统临时目录建立绘图缓存；本程序自己指定到项目内，不需要它
a.scripts = [s for s in a.scripts if s[0] != "pyi_rth_mplconfig"]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="finance-manager", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="finance-manager")
app = BUNDLE(
    coll,
    name="个人财务管理.app",
    bundle_identifier="local.finance-manager",
    info_plist={
        "CFBundleDisplayName": "个人财务管理",
        "CFBundleDevelopmentRegion": "zh_CN",
        "NSHighResolutionCapable": True,
        "NSRequiresAquaSystemAppearance": False,
    },
)
