"""PDF 读取。PyPDF2 已停止维护并有已知漏洞，改用它的后继 pypdf。"""
try:
    from pypdf import PdfReader
except ImportError:  # 刚更新程序、还没联网装上新组件时先用旧的
    from PyPDF2 import PdfReader

__all__ = ["PdfReader"]
