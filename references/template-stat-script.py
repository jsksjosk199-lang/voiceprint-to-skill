# -*- coding: utf-8 -*-
"""中文表达统计模板。Python 3.9+，只读输入，不写文件。

传入语料目录或用 --demo 运行六份虚构样例。也可修改 CORPUS 后直接运行。
只查目录第一层的 TXT。先用 --counts-only 查覆盖情况，用 --list-files 在本机复核。
每条正文行为一个断句单元。默认报告会包含短语，原文和报告都应留在私有工作区。
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import statistics
import sys

CORPUS = r"改成你的语料目录"
HEADER = re.compile(r"^(?:标题|UP主|BV号|时长|播放|字幕来源)\s*[:：]", re.I)
KIND = re.compile(r"^(?:材料类型|语料类型)\s*[:：]\s*(.+)$")
SUMMARY = re.compile(r"(?:(?:AI|自动)\s*)?(?:摘要|summary)", re.I)
SUMMARY_NAME = re.compile(r"(?:^|\.)(?:摘要|summary)\.txt$", re.I)
CHINESE_RUN = re.compile(r"[\u4e00-\u9fff]+")
END_PUNCTUATION = "。？！!?，,；;：:、…—.\"'”’）)]】}」』〉》"


DEMO = {
    "01-讲解.txt": "标题：整理笔记\n大家先记三件事。\n记得检查。\n记得检查。\n",
    "02-副本.TXT": "\ufeff字幕来源：合成示例\r\n====\r\n  大家先记三件事。  \r\n记得检查。\r\n\r\n记得检查。\r\n",
    "03-练习.txt": "先写下你的问题。\n然后再核对一遍吧。\n",
    "04-摘要.txt": "材料类型：摘要\n大家可以试一试。\n",
    "05-空白.txt": "标题：无正文\n\n====\n",
    "README.txt": "这份文件只说明示例。\n",
}


def body_lines(text):
    """None 表示开头有明确的摘要标记，空元组表示没有正文。"""
    body = []
    for raw in text.removeprefix("\ufeff").splitlines():
        line = raw.strip()
        if not line or line.startswith("====") or HEADER.match(line):
            continue
        kind = KIND.fullmatch(line) if not body else None
        if kind:
            if SUMMARY.fullmatch(kind[1]):
                return None
            continue
        body.append(line)
    return tuple(body)


def read_body(path):
    """保留原有单文件调用方式。"""
    return list(body_lines(path.read_text(encoding="utf-8-sig")) or ())


def sources(corpus, demo):
    if demo:
        for name, text in sorted(DEMO.items()):
            yield name, False, lambda text=text: text
        return
    if not corpus.is_dir():
        raise ValueError("找不到语料目录。请传入实际路径，或先修改 CORPUS。")
    for path in sorted(corpus.iterdir(), key=lambda p: (p.name.casefold(), p.name)):
        if path.suffix.lower() != ".txt":
            continue
        # 链接可能指向用户没有选择的资料，跳过且不读取目标。
        if path.is_symlink():
            yield path.name, True, None
        elif path.is_file():
            yield path.name, False, lambda path=path: path.read_text(encoding="utf-8-sig")


def scan(corpus, *, demo=False, keep_duplicates=False):
    """按文件核对。正文有意重复的行、标点和段落边界都保留。"""
    files = []
    seen = {}
    segments = []
    excluded = dict(readme=0, link=0, summary=0, empty=0, duplicate=0)
    for name, link, load in sources(corpus, demo):
        row = {"name": name}
        files.append(row)
        if link:
            reason = "link"
        elif "readme" in name.casefold():
            reason = "readme"
        elif SUMMARY_NAME.search(name):
            reason = "summary"
        else:
            lines = body_lines(load())
            if lines is None:
                reason = "summary"
            elif not lines:
                reason = "empty"
            elif not keep_duplicates and lines in seen:
                reason = "duplicate"
                row["duplicate_of"] = seen[lines]
            else:
                seen.setdefault(lines, name)
                segments.extend(lines)
                row.update(status="included", body_lines=len(lines))
                continue
        row["status"] = reason
        excluded[reason] += 1
    counts = {
        "txt_entries": len(files),
        "included_files": len(files) - sum(excluded.values()),
        "excluded": excluded,
        "body_lines": len(segments),
        "chinese_chars": sum(len(run) for line in segments for run in CHINESE_RUN.findall(line)),
    }
    return counts, files, segments


def analyze(corpus, *, demo=False, keep_duplicates=False, counts_only=False, list_files=False):
    counts, files, segments = scan(corpus, demo=demo, keep_duplicates=keep_duplicates)
    if counts_only or list_files:
        report = {**counts, "files": files} if list_files else counts
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return bool(segments)
    excluded = counts["excluded"]
    print(f"第一层 TXT 条目 {counts['txt_entries']}，纳入 {counts['included_files']}。"
          f"跳过说明 {excluded['readme']}、链接 {excluded['link']}、摘要 {excluded['summary']}、"
          f"无正文 {excluded['empty']}、整篇重复 {excluded['duplicate']}。")
    if not segments:
        raise ValueError("没有可统计的正文。请检查目录第一层的 TXT 和材料标记。")
    # 连续中文片段分别统计，避免跨行、跨文件、跨标点拼出不存在的词。
    runs = [run for segment in segments for run in CHINESE_RUN.findall(segment)]
    chinese_count = counts["chinese_chars"]
    count_word = lambda word: sum(run.count(word) for run in runs)
    print(f"文件数:{counts['included_files']}  断句单元:{len(segments)}  纯中文字符:{chinese_count}")
    print("口径：每条正文行为一个单元；行长含标点和非中文字符；中文密度以中文字符数为分母。")

    endings = Counter()
    for segment in segments:
        ending = segment.rstrip().rstrip(END_PUNCTUATION).rstrip()
        match = re.search(r"[呢啊哈吧呀啦嘛]$", ending)
        if match:
            endings[match.group()] += 1
    print("\n【句末语气词】", dict(endings.most_common()))

    print("\n【口头禅频次】")
    for word in ["大家", "其实", "但是", "所以", "比如", "说实话", "对不对", "是不是",
                 "对吧", "真的", "而且", "然后", "一定要", "说白了"]:
        count = count_word(word)
        if count:
            print(f"  {word}: {count}")

    print("\n【人称密度】（字面计数：我包含我们中的我，各项可能重叠）")
    for word in ["你", "我", "我们"]:
        count = count_word(word)
        density = f"{count * 1000 / chinese_count:.0f}/千字" if chinese_count else "不适用：无中文字符"
        print(f"  {word}:{count}({density})")
    print("  人称频次是观察指标；结合上下文分析，不能直接证明文体或效果。")

    lengths = [len(segment) for segment in segments]
    print(f"\n【行长】平均{statistics.mean(lengths):.1f}字  中位数{statistics.median(lengths):g}"
          f"  最短{min(lengths)}  最长{max(lengths)}")
    print(f"  <=10字占比:{sum(length <= 10 for length in lengths) / len(lengths):.0%}"
          f"  <=20字占比:{sum(length <= 20 for length in lengths) / len(lengths):.0%}")

    bigrams = Counter(run[index:index + 2] for run in runs for index in range(len(run) - 1))
    print("\n【高频2字片段TOP40（片段不等于分词结果）】")
    for word, count in bigrams.most_common(40):
        print(f"  {word}:{count}")
    print("\n【呢化连接词】")
    for word in ["但是呢", "所以呢", "然后呢", "而且呢", "其实呢", "这个呢"]:
        count = count_word(word)
        if count:
            print(f"  {word}: {count}")
    for width in [2, 3]:
        print(f"\n【行首{width}字TOP20（保留原行标点）】")
        starts = Counter(segment[:width] for segment in segments if len(segment) >= width)
        for word, count in starts.most_common(20):
            print(f"  {word}:{count}")
    punctuated = sum(bool(re.search(r"[。？！，]", segment)) for segment in segments)
    print(f"\n【标点观察】含常见中文标点的行:{punctuated}/{len(segments)}；转写标点可能由转写工具加入。")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", nargs="?", type=Path, help="本地 TXT 目录")
    parser.add_argument("--demo", action="store_true", help="使用内置虚构样例，不扫描磁盘")
    parser.add_argument("--keep-duplicates", action="store_true", help="将正文完全相同的文件分别计入")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--counts-only", action="store_true", help="只输出汇总数量的 JSON，不列文件名和短语")
    mode.add_argument("--list-files", action="store_true", help="输出含文件名和排除原因的 JSON，仅供私下核对")
    args = parser.parse_args()
    if args.demo and args.corpus is not None:
        parser.error("--demo 不接受语料目录")
    try:
        available = analyze(args.corpus or Path(CORPUS), demo=args.demo,
                            keep_duplicates=args.keep_duplicates,
                            counts_only=args.counts_only, list_files=args.list_files)
    except (ValueError, OSError, UnicodeError) as error:
        reason = "请检查目录、文件权限和 UTF-8 编码。" if args.counts_only else str(error)
        print(f"统计失败。{reason}", file=sys.stderr)
        return 1
    return 0 if available else 1


if __name__ == "__main__":
    sys.exit(main())
