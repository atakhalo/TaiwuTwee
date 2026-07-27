# TaiwuTwee 太吾绘卷剧情导出

## 概述
将《太吾绘卷》的剧情文本导出为 `.twee` 文件，可使用 Twine https://twinery.org/ 进行查看

在线体验： https://atakhalo.github.io/TaiwuTwee/
演示视频：https://www.bilibili.com/video/BV1Mp3E68ExY/

## 展示
总览
![总览](DocsImg/overview.jpg)
可选选项
![可选选项](DocsImg/option1.jpg)
立场选项
![立场选项](DocsImg/option2.jpg)
界面
![界面](DocsImg/gui.jpg)


## 使用
前置： 
需准备反编译工具 dnSpy
https://github.com/dnSpyEx/dnSpy
需有python运行环境

使用
1. 运行 runGui.bat
2. 选择游戏目录，通常默认即可
3. 切到目标选择页 选择你要导出的事件包（可多选）
4. 切到反编译页，指定 dnSpy 路径，点击反编译
5. 切到导出Twee页，点击导出即可

## 关于标签文本
1. 游戏中动态的文本，比如太吾姓名、门派掌门姓名等，在文本中是标签形式
2. 可以在 whitelist_tags 将某些标签固定替换为 自定义文本
3. 如：
	1. `(r'<Character\s+key=RoleTaiwu\s+str=Name\s*/>', '太吾茄'),` 
	2. 表示替换 `<Character key=RoleTaiwu str=Name />`为 太吾茄

## 文档
[管理器GUI](./Docs/管理器GUI.md)
[太吾绘卷剧情提取](./Docs/太吾绘卷剧情提取.md)
