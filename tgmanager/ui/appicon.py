"""The app's own icon: a blue rounded square with a white "add person" sign, drawn at any size."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap

TOP = "#3fb8f5"
BOTTOM = "#1677d2"


def app_icon_pixmap(size):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 100, size / 100)          # draw on a 100 x 100 grid

    tile = QPainterPath()
    tile.addRoundedRect(QRectF(4, 4, 92, 92), 22, 22)
    grad = QLinearGradient(QPointF(0, 4), QPointF(0, 96))
    grad.setColorAt(0, QColor(TOP))
    grad.setColorAt(1, QColor(BOTTOM))
    p.fillPath(tile, grad)

    white = QColor("white")
    p.setPen(Qt.NoPen)
    p.setBrush(white)
    p.drawEllipse(QPointF(41, 39), 13.5, 13.5)                     # head
    body = QPainterPath()
    body.addEllipse(QRectF(17, 58, 48, 46))                        # shoulders, cut off flat at the bottom
    cut = QPainterPath()
    cut.addRect(QRectF(0, 0, 100, 80))
    p.drawPath(body.intersected(cut))

    p.drawRoundedRect(QRectF(66, 40, 22, 7), 3.5, 3.5)             # plus sign
    p.drawRoundedRect(QRectF(73.5, 32.5, 7, 22), 3.5, 3.5)
    p.end()
    return pm


def app_icon():
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(app_icon_pixmap(s))
    return icon
