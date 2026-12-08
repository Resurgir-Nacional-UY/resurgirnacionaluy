#!/usr/bin/env python3
"""Genera og-image-vision.jpg, og-image-formacion.jpg y og-image-fe.jpg (miniaturas de esas
paginas fijas). Igual que og-image.jpg (portada), estas no forman parte de
render_articles.py ni render_biblioteca.py: se corren a mano cuando se
quiere cambiar el fondo o el texto.

Correr desde la raiz del repo:  python scripts/make_page_og.py
"""
import os

import og_image

ROOT = og_image.ROOT
BACKGROUND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fondo-banderas.jpg")


def main():
    og_image.make_og_image(
        "Documento del movimiento", "Visión de Resurgir Nacional",
        "Visión, valores y estructura de acción del movimiento",
        os.path.join(ROOT, "og-image-vision.jpg"), background=BACKGROUND, fmt="JPEG",
    )
    print("escrito: og-image-vision.jpg")

    og_image.make_og_image(
        "Recursos del movimiento", "Formación",
        "Material para conocer y difundir las ideas del movimiento",
        os.path.join(ROOT, "og-image-formacion.jpg"), background=BACKGROUND, fmt="JPEG",
    )
    print("escrito: og-image-formacion.jpg")

    og_image.make_og_image(
        "Fe", "Oraciones por Uruguay y lecturas de la Santa Misa",
        "Catolicismo en Uruguay",
        os.path.join(ROOT, "og-image-fe.jpg"), background=os.path.join(os.path.dirname(BACKGROUND), "fondo-fe.jpg"), fmt="JPEG",
    )
    print("escrito: og-image-fe.jpg")

    og_image.make_og_image(
        "Devoción mariana · 8 de diciembre", "La Hora de Gracia",
        "Cada 8 de diciembre, de 12 a 13 h",
        os.path.join(ROOT, "og-image-hora-de-gracia.jpg"), background=os.path.join(os.path.dirname(BACKGROUND), "fondo-fe.jpg"), fmt="JPEG",
    )
    print("escrito: og-image-hora-de-gracia.jpg")


if __name__ == "__main__":
    main()
