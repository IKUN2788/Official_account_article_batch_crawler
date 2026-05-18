import os
import re
import sys
import html
import time
import traceback
from dataclasses import dataclass
from urllib.parse import urlparse

import requests
from PyQt5.QtCore import QObject, QThread, pyqtSignal, Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QProgressBar,
    QSplitter,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None


APP_NAME = "公众号文章提取器"
APP_AUTHOR = "小庄学Python"
DEFAULT_OUTPUT_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "公众号文章")


@dataclass
class ArticleResult:
    url: str
    title: str
    author: str
    publish_time: str
    content: str
    html_content: str
    success: bool
    error: str = ""
    file_path: str = ""


class ArticleExtractor:
    URL_PATTERN = re.compile(r"https?://[^\s\"'<>，。；、]+", re.IGNORECASE)

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 MicroMessenger/8.0",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Connection": "keep-alive",
            }
        )

    @classmethod
    def parse_urls(cls, text):
        urls = []
        seen = set()
        for match in cls.URL_PATTERN.findall(text or ""):
            url = match.strip().rstrip(").,;，。；、")
            if url and url not in seen:
                seen.add(url)
                urls.append(url)
        return urls

    def fetch_article(self, url):
        try:
            response = self.session.get(url, timeout=20)
            response.raise_for_status()
            response.encoding = response.apparent_encoding or response.encoding
            page_html = response.text
            return self.parse_article(url, page_html)
        except Exception as exc:
            return ArticleResult(
                url=url,
                title="提取失败",
                author="",
                publish_time="",
                content="",
                html_content="",
                success=False,
                error=f"{exc}\n{traceback.format_exc(limit=1)}",
            )

    def parse_article(self, url, page_html):
        if BeautifulSoup is None:
            return self.parse_article_without_bs4(url, page_html)

        soup = BeautifulSoup(page_html, "html.parser")
        title = self.clean_text(self.get_meta_content(soup, "og:title") or self.get_text_by_id(soup, "activity-name") or soup.title.string if soup.title else "")
        author = self.clean_text(self.get_meta_content(soup, "author") or self.get_text_by_id(soup, "js_name") or self.get_text_by_class(soup, "rich_media_meta_text"))
        publish_time = self.clean_text(self.get_text_by_id(soup, "publish_time") or self.extract_publish_time(page_html))

        content_node = soup.find(id="js_content") or soup.find(class_="rich_media_content") or soup.find("article")
        if content_node:
            for tag in content_node.find_all(["script", "style", "iframe"]):
                tag.decompose()
            content = self.clean_article_text(content_node.get_text("\n"))
            html_content = str(content_node)
        else:
            content = self.clean_article_text(soup.get_text("\n"))
            html_content = ""

        if not title:
            title = self.title_from_url(url)
        if not content:
            return ArticleResult(url, title, author, publish_time, "", html_content, False, "未能解析到正文内容")

        return ArticleResult(url, title, author, publish_time, content, html_content, True)

    def parse_article_without_bs4(self, url, page_html):
        title = self.clean_text(self.match_first(page_html, [r"var msg_title = ['\"](.*?)['\"]", r"<title[^>]*>(.*?)</title>", r"<h1[^>]*id=['\"]activity-name['\"][^>]*>(.*?)</h1>"]))
        author = self.clean_text(self.match_first(page_html, [r"var nickname = ['\"](.*?)['\"]", r"<a[^>]*id=['\"]js_name['\"][^>]*>(.*?)</a>"]))
        publish_time = self.clean_text(self.extract_publish_time(page_html))
        content_html = self.match_first(page_html, [r"<div[^>]*id=['\"]js_content['\"][^>]*>(.*?)</div>\s*<script", r"<div[^>]*class=['\"][^'\"]*rich_media_content[^'\"]*['\"][^>]*>(.*?)</div>"])
        content = self.clean_article_text(re.sub(r"<[^>]+>", "\n", content_html))
        if not title:
            title = self.title_from_url(url)
        if not content:
            return ArticleResult(url, title, author, publish_time, "", content_html, False, "未安装 beautifulsoup4，且正则解析正文失败")
        return ArticleResult(url, title, author, publish_time, content, content_html, True)

    @staticmethod
    def get_meta_content(soup, name):
        meta = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
        return meta.get("content", "") if meta else ""

    @staticmethod
    def get_text_by_id(soup, element_id):
        node = soup.find(id=element_id)
        return node.get_text(" ", strip=True) if node else ""

    @staticmethod
    def get_text_by_class(soup, class_name):
        node = soup.find(class_=class_name)
        return node.get_text(" ", strip=True) if node else ""

    @staticmethod
    def extract_publish_time(page_html):
        patterns = [
            r"var ct = ['\"](\d{10})['\"]",
            r"publish_time\s*=\s*['\"]([^'\"]+)['\"]",
            r"<em[^>]*id=['\"]publish_time['\"][^>]*>(.*?)</em>",
        ]
        value = ArticleExtractor.match_first(page_html, patterns)
        if value and value.isdigit() and len(value) == 10:
            return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(value)))
        return value

    @staticmethod
    def match_first(text, patterns):
        for pattern in patterns:
            match = re.search(pattern, text or "", re.S | re.I)
            if match:
                return html.unescape(match.group(1))
        return ""

    @staticmethod
    def clean_text(text):
        text = html.unescape(text or "")
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text)
        return text.strip()

    @staticmethod
    def clean_article_text(text):
        text = html.unescape(text or "")
        text = text.replace("\xa0", " ")
        lines = []
        for line in text.splitlines():
            line = re.sub(r"\s+", " ", line).strip()
            if line:
                lines.append(line)
        return "\n\n".join(lines)

    @staticmethod
    def title_from_url(url):
        parsed = urlparse(url)
        return parsed.netloc or "未命名文章"

    @staticmethod
    def safe_filename(name):
        name = re.sub(r"[\\/:*?\"<>|]", "_", name or "未命名文章")
        name = re.sub(r"\s+", " ", name).strip()
        return name[:80] or "未命名文章"

    @classmethod
    def save_article(cls, article, output_dir):
        os.makedirs(output_dir, exist_ok=True)
        filename = f"{cls.safe_filename(article.title)}.txt"
        file_path = os.path.join(output_dir, filename)
        index = 1
        while os.path.exists(file_path):
            filename = f"{cls.safe_filename(article.title)}_{index}.txt"
            file_path = os.path.join(output_dir, filename)
            index += 1

        content = [
            f"标题：{article.title}",
            f"作者：{article.author}",
            f"发布时间：{article.publish_time}",
            f"原文链接：{article.url}",
            "",
            article.content,
        ]
        with open(file_path, "w", encoding="utf-8") as file:
            file.write("\n".join(content))
        article.file_path = file_path
        return file_path


class DownloadWorker(QObject):
    progress = pyqtSignal(int, int)
    message = pyqtSignal(str)
    article_ready = pyqtSignal(object)
    finished = pyqtSignal()

    def __init__(self, urls, output_dir, auto_save):
        super().__init__()
        self.urls = urls
        self.output_dir = output_dir
        self.auto_save = auto_save
        self.extractor = ArticleExtractor()
        self._running = True

    def stop(self):
        self._running = False

    def run(self):
        total = len(self.urls)
        for index, url in enumerate(self.urls, start=1):
            if not self._running:
                break
            self.message.emit(f"正在提取：{url}")
            article = self.extractor.fetch_article(url)
            if article.success and self.auto_save:
                try:
                    ArticleExtractor.save_article(article, self.output_dir)
                except Exception as exc:
                    article.success = False
                    article.error = f"保存失败：{exc}"
            self.article_ready.emit(article)
            self.progress.emit(index, total)
        self.message.emit("任务完成")
        self.finished.emit()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.extractor = ArticleExtractor()
        self.results = []
        self.worker = None
        self.thread = None
        self.setup_ui()

    def setup_ui(self):
        self.setWindowTitle(f"{APP_NAME} - 作者：{APP_AUTHOR}")
        self.resize(1100, 720)

        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)

        title = QLabel(APP_NAME)
        title.setAlignment(Qt.AlignCenter)
        title.setFont(QFont("Microsoft YaHei", 22, QFont.Bold))
        subtitle = QLabel(f"作者：{APP_AUTHOR}")
        subtitle.setAlignment(Qt.AlignCenter)
        subtitle.setFont(QFont("Microsoft YaHei", 10))

        input_group = QGroupBox("文章链接")
        input_layout = QVBoxLayout(input_group)
        self.url_input = QPlainTextEdit()
        self.url_input.setPlaceholderText("在这里粘贴一个或多个公众号文章链接，支持从一段文字中自动识别多个 URL")
        self.url_input.textChanged.connect(self.auto_parse_urls)
        input_layout.addWidget(self.url_input)

        button_layout = QHBoxLayout()
        self.paste_button = QPushButton("点击粘贴")
        self.add_button = QPushButton("解析并添加 URL")
        self.clear_button = QPushButton("清空")
        self.download_button = QPushButton("一键下载")
        self.stop_button = QPushButton("停止")
        self.stop_button.setEnabled(False)
        button_layout.addWidget(self.paste_button)
        button_layout.addWidget(self.add_button)
        button_layout.addWidget(self.clear_button)
        button_layout.addStretch()
        button_layout.addWidget(self.download_button)
        button_layout.addWidget(self.stop_button)
        input_layout.addLayout(button_layout)

        settings_group = QGroupBox("保存设置")
        settings_layout = QGridLayout(settings_group)
        self.output_dir_input = QLineEdit(DEFAULT_OUTPUT_DIR)
        self.choose_dir_button = QPushButton("选择目录")
        self.auto_save_check = QCheckBox("下载后自动保存为 TXT")
        self.auto_save_check.setChecked(True)
        settings_layout.addWidget(QLabel("保存目录："), 0, 0)
        settings_layout.addWidget(self.output_dir_input, 0, 1)
        settings_layout.addWidget(self.choose_dir_button, 0, 2)
        settings_layout.addWidget(self.auto_save_check, 1, 1)

        splitter = QSplitter(Qt.Horizontal)
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.addWidget(QLabel("待下载 URL / 提取结果"))
        self.url_list = QListWidget()
        left_layout.addWidget(self.url_list)

        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.addWidget(QLabel("文章内容预览"))
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        right_layout.addWidget(self.preview)
        splitter.addWidget(left_panel)
        splitter.addWidget(right_panel)
        splitter.setSizes([360, 720])

        self.progress = QProgressBar()
        self.progress.setValue(0)

        root_layout.addWidget(title)
        root_layout.addWidget(subtitle)
        root_layout.addWidget(input_group)
        root_layout.addWidget(settings_group)
        root_layout.addWidget(splitter, 1)
        root_layout.addWidget(self.progress)

        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("就绪")

        self.paste_button.clicked.connect(self.paste_from_clipboard)
        self.add_button.clicked.connect(self.add_urls_from_input)
        self.clear_button.clicked.connect(self.clear_all)
        self.download_button.clicked.connect(self.start_download)
        self.stop_button.clicked.connect(self.stop_download)
        self.choose_dir_button.clicked.connect(self.choose_output_dir)
        self.url_list.currentItemChanged.connect(self.show_selected_article)

    def paste_from_clipboard(self):
        text = QApplication.clipboard().text()
        if not text:
            QMessageBox.information(self, "提示", "剪贴板中没有文本内容")
            return
        current = self.url_input.toPlainText().strip()
        self.url_input.setPlainText(f"{current}\n{text}".strip() if current else text)
        self.add_urls_from_input()

    def auto_parse_urls(self):
        urls = self.extractor.parse_urls(self.url_input.toPlainText())
        self.statusBar().showMessage(f"已识别 {len(urls)} 个 URL")

    def add_urls_from_input(self):
        urls = self.extractor.parse_urls(self.url_input.toPlainText())
        if not urls:
            QMessageBox.warning(self, "提示", "没有识别到有效 URL")
            return

        existing = {self.url_list.item(i).data(Qt.UserRole).get("url") for i in range(self.url_list.count())}
        added = 0
        for url in urls:
            if url in existing:
                continue
            item = QListWidgetItem(url)
            item.setData(Qt.UserRole, {"url": url, "article": None})
            self.url_list.addItem(item)
            existing.add(url)
            added += 1
        self.statusBar().showMessage(f"新增 {added} 个 URL，当前共 {self.url_list.count()} 个")

    def clear_all(self):
        if self.thread and self.thread.isRunning():
            QMessageBox.warning(self, "提示", "请先停止当前下载任务")
            return
        self.url_input.clear()
        self.url_list.clear()
        self.preview.clear()
        self.results.clear()
        self.progress.setValue(0)
        self.statusBar().showMessage("已清空")

    def choose_output_dir(self):
        directory = QFileDialog.getExistingDirectory(self, "选择保存目录", self.output_dir_input.text() or DEFAULT_OUTPUT_DIR)
        if directory:
            self.output_dir_input.setText(directory)

    def collect_urls(self):
        self.add_urls_from_input()
        urls = []
        for i in range(self.url_list.count()):
            data = self.url_list.item(i).data(Qt.UserRole)
            urls.append(data.get("url"))
        return urls

    def start_download(self):
        urls = self.collect_urls()
        if not urls:
            return

        output_dir = self.output_dir_input.text().strip() or DEFAULT_OUTPUT_DIR
        self.progress.setMaximum(len(urls))
        self.progress.setValue(0)
        self.download_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.results.clear()

        self.thread = QThread()
        self.worker = DownloadWorker(urls, output_dir, self.auto_save_check.isChecked())
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.update_progress)
        self.worker.message.connect(self.statusBar().showMessage)
        self.worker.article_ready.connect(self.handle_article)
        self.worker.finished.connect(self.finish_download)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.start()

    def stop_download(self):
        if self.worker:
            self.worker.stop()
            self.statusBar().showMessage("正在停止任务...")

    def update_progress(self, current, total):
        self.progress.setMaximum(total)
        self.progress.setValue(current)

    def handle_article(self, article):
        self.results.append(article)
        target_item = None
        for i in range(self.url_list.count()):
            item = self.url_list.item(i)
            data = item.data(Qt.UserRole)
            if data.get("url") == article.url:
                target_item = item
                data["article"] = article
                item.setData(Qt.UserRole, data)
                break

        if target_item:
            status = "成功" if article.success else "失败"
            saved = f" | {article.file_path}" if article.file_path else ""
            target_item.setText(f"[{status}] {article.title} - {article.url}{saved}")
            self.url_list.setCurrentItem(target_item)

    def show_selected_article(self, current, previous):
        if not current:
            return
        data = current.data(Qt.UserRole)
        article = data.get("article")
        if not article:
            self.preview.setPlainText(data.get("url", ""))
            return

        if article.success:
            text = "\n".join(
                [
                    f"标题：{article.title}",
                    f"作者：{article.author}",
                    f"发布时间：{article.publish_time}",
                    f"原文链接：{article.url}",
                    f"保存路径：{article.file_path}",
                    "",
                    article.content,
                ]
            )
        else:
            text = f"提取失败\n\n链接：{article.url}\n错误：{article.error}"
        self.preview.setPlainText(text)

    def finish_download(self):
        self.download_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        success_count = sum(1 for result in self.results if result.success)
        fail_count = len(self.results) - success_count
        self.statusBar().showMessage(f"完成：成功 {success_count} 篇，失败 {fail_count} 篇")
        QMessageBox.information(self, "任务完成", f"成功：{success_count} 篇\n失败：{fail_count} 篇")

    def closeEvent(self, event):
        if self.worker:
            self.worker.stop()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
