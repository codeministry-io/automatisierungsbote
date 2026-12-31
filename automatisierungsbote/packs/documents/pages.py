"""The page images of a document and the hash of its file, without Frappe and without a model.

`render` takes the bytes of a PDF or of an image and answers the pages as JPEG, each with its long edge at
`LONG_EDGE` pixels, or at the long edge it is given (an image is only ever made smaller), and at most `PAGE_CAP` of them; a document with more pages
is marked as capped, so that what the reader did not see is recorded. It never raises."""

import hashlib
import io
from typing import NamedTuple

import pypdfium2
from PIL import Image, ImageOps, UnidentifiedImageError

LONG_EDGE = 2000
"""Pixels on the long edge: about 170 dpi on A4, below the size at which a reading model scales a page down."""
AGAIN_LONG_EDGE = 1600
"""Pixels on the long edge of the second reading of a document without a text layer: about 140 dpi on A4, so that the
second request shows the model other pixels of the same pages."""
PAGE_CAP = 8
"""At most this many pages of a document are rendered, the first ones."""
JPEG_QUALITY = 85
MEDIA_TYPE = "image/jpeg"
MAX_BYTES = 25 * 1024 * 1024
"""The largest file rendered."""
IMAGE_FORMATS = ("JPEG", "MPO", "PNG", "WEBP")
"""The formats of an image that is read as a single page. `MPO` is how the photo of many phones reads: a JPEG that
carries further pictures after the photo, such as its preview; the photo, the first one, is the page."""

NOT_A_DOCUMENT = "not_a_document"
TOO_LARGE = "too_large"
ENCRYPTED_PDF = "encrypted_pdf"
UNREADABLE = "unreadable"


class Pages(NamedTuple):
	"""The rendered pages, how many the document has, and why there are none."""

	images: tuple[bytes, ...]
	total: int
	reason: str

	@property
	def capped(self) -> bool:
		"""Whether the document has more pages than were rendered."""
		return self.total > len(self.images)


def file_hash(content: bytes) -> str:
	"""The SHA-256 of the file as lower-case hexadecimal, the identity of a document."""
	return hashlib.sha256(content).hexdigest()


def render(content: bytes, long_edge: int = LONG_EDGE) -> Pages:
	"""The page images of a PDF or an image file, at `long_edge` pixels; no images and the reason for any other file
	or a damaged one."""
	if len(content) > MAX_BYTES:
		return Pages((), 0, TOO_LARGE)
	try:
		if b"%PDF-" in content[:1024]:
			return _render_pdf(content, long_edge)
		return _render_image(content, long_edge)
	except pypdfium2.PdfiumError as error:
		return Pages((), 0, ENCRYPTED_PDF if "password" in str(error).lower() else UNREADABLE)
	except UnidentifiedImageError, Image.DecompressionBombError:
		return Pages((), 0, NOT_A_DOCUMENT)
	except OSError, ValueError, ZeroDivisionError:
		return Pages((), 0, UNREADABLE)


def _render_pdf(content: bytes, long_edge: int) -> Pages:
	document = pypdfium2.PdfDocument(content)
	try:
		total = len(document)
		images = []
		for index in range(min(total, PAGE_CAP)):
			page = document[index]
			scale = long_edge / max(page.get_size())
			images.append(_jpeg(page.render(scale=scale).to_pil()))
		return Pages(tuple(images), total, "")
	finally:
		document.close()


def _render_image(content: bytes, long_edge: int) -> Pages:
	with Image.open(io.BytesIO(content)) as image:
		if image.format not in IMAGE_FORMATS:
			return Pages((), 0, NOT_A_DOCUMENT)
		image.load()
		image = _upright(image)
		longest = max(image.size)
		if longest > long_edge:
			image = image.resize(
				tuple(max(1, round(side * long_edge / longest)) for side in image.size),
				Image.Resampling.LANCZOS,
			)
		return Pages((_jpeg(image),), 1, "")


def _upright(image: Image.Image) -> Image.Image:
	"""The photo turned as its EXIF orientation says: the JPEG that is sent carries none. A photo whose EXIF data
	cannot be read is taken as it is."""
	try:
		return ImageOps.exif_transpose(image)
	except Exception:
		return image


def _jpeg(image: Image.Image) -> bytes:
	"""The image as JPEG; transparency is flattened onto white, as a printed page has no transparency."""
	if image.mode in ("RGBA", "LA", "P"):
		image = image.convert("RGBA")
		flat = Image.new("RGB", image.size, "white")
		flat.paste(image, mask=image.getchannel("A"))
		image = flat
	elif image.mode != "RGB":
		image = image.convert("RGB")
	buffer = io.BytesIO()
	image.save(buffer, "JPEG", quality=JPEG_QUALITY)
	return buffer.getvalue()
