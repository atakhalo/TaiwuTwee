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

## 使用
前置
需要先将 剧情dll反编译成cs
1. 可以使用 dnspy 导出
	1. `"你的路径\dnSpy.Console.exe" "C:\Program Files (x86)\Steam\steamapps\common\The Scroll Of Taiwu\Event\EventLib\Taiwu_EventPackage_SectMainStoryRanshanAdventure2.dll" -o "TaiwuEventDllOutput\Taiwu_EventPackage_SectMainStoryRanshanAdventure2"`
2. 批量导出(较久)
	1. `"你的路径\dnSpy.Console.exe" -r "C:\Program Files (x86)\Steam\steamapps\common\The Scroll Of Taiwu\Event\EventLib\" -o "TaiwuEventDllOutput"`

开始使用
导出 然山-三宗比武
`python taiwu_twee_converter.py Taiwu_EventPackage_SectMainStoryRanshanAdventure2`

`python taiwu_twee_converter.py <文件名>`
1. 不指定文件名则全部导出
2. `--output`  `-o` 指定 输出路径, 默认 twee_output
3. `--dll-dir` 指定 dll 导出的cs目录，默认 TaiwuEventDllOutput
3. `--lang-dir` 指定 事件文本本地化目录
	1. 默认 C:\Program Files (x86)\Steam\steamapps\common\The Scroll Of Taiwu\Event\EventLanguages
4. `--override-dir` 指定 yaml目录。
	1. yaml 可手动指定节点关系，通常不需要，详见文档[太吾绘卷剧情提取](./Docs/太吾绘卷剧情提取.md)）



