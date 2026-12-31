"""The page images of a document and the hash of its file."""

import hashlib
import io
import struct
import tomllib
from pathlib import Path
from unittest import TestCase, mock

from PIL import Image

from automatisierungsbote.packs.documents import pages
from automatisierungsbote.tests import documents_files as files


def image_file(size: tuple[int, int], mode: str = "RGB", form: str = "PNG", colour="red") -> bytes:
	buffer = io.BytesIO()
	Image.new(mode, size, colour).save(buffer, form)
	return buffer.getvalue()


def decoded(jpeg: bytes) -> Image.Image:
	image = Image.open(io.BytesIO(jpeg))
	image.load()
	return image


class TestFileHash(TestCase):
	def test_the_sha_256_in_lower_case_hexadecimal(self):
		self.assertEqual(pages.file_hash(b"abc"), hashlib.sha256(b"abc").hexdigest())
		self.assertEqual(
			pages.file_hash(b""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
		)


class TestRenderPdf(TestCase):
	def test_the_long_edge_of_a_page_is_the_limit(self):
		result = pages.render(files.pdf(["Rechnung", "Seite zwei"]))
		self.assertEqual((result.reason, result.total, len(result.images), result.capped), ("", 2, 2, False))
		for jpeg in result.images:
			image = decoded(jpeg)
			self.assertEqual(image.format, "JPEG")
			self.assertEqual(max(image.size), pages.LONG_EDGE)
		self.assertEqual(decoded(result.images[0]).size, (1414, 2000))

	def test_a_landscape_page_is_limited_on_its_width(self):
		result = pages.render(files.pdf(["Breit"], size=(842, 595)))
		self.assertEqual(decoded(result.images[0]).size, (2000, 1414))

	def test_a_small_page_is_enlarged_to_the_limit(self):
		result = pages.render(files.pdf(["Klein"], size=(100, 50)))
		self.assertEqual(decoded(result.images[0]).size, (2000, 1000))

	def test_the_page_has_content(self):
		blank = decoded(pages.render(files.pdf([""])).images[0])
		written = decoded(pages.render(files.pdf(["Rechnung"])).images[0])
		self.assertEqual(blank.getextrema(), ((255, 255), (255, 255), (255, 255)))
		self.assertNotEqual(written.getextrema(), blank.getextrema())

	def test_at_most_the_cap_is_rendered_and_the_cap_is_recorded(self):
		result = pages.render(files.pdf([f"Seite {number}" for number in range(pages.PAGE_CAP + 3)]))
		self.assertEqual(len(result.images), pages.PAGE_CAP)
		self.assertEqual(result.total, pages.PAGE_CAP + 3)
		self.assertTrue(result.capped)

	def test_exactly_the_cap_is_not_capped(self):
		result = pages.render(files.pdf(["x"] * pages.PAGE_CAP))
		self.assertEqual((len(result.images), result.total, result.capped), (pages.PAGE_CAP,) * 2 + (False,))

	def test_a_file_that_needs_a_password_is_not_rendered(self):
		result = pages.render(files.locked(files.pdf(["Rechnung"]), "secret"))
		self.assertEqual(result, ((), 0, pages.ENCRYPTED_PDF))
		self.assertFalse(result.capped)

	def test_a_file_encrypted_with_an_owner_password_only_is_rendered(self):
		result = pages.render(files.owner_locked(files.pdf(["Rechnung"])))
		self.assertEqual((result.reason, len(result.images)), ("", 1))

	def test_a_damaged_pdf_is_not_rendered(self):
		self.assertEqual(pages.render(b"%PDF-1.4\nnot a document"), ((), 0, pages.UNREADABLE))

	def test_a_page_without_a_size_is_not_rendered(self):
		with mock.patch.object(pages.pypdfium2.PdfPage, "get_size", return_value=(0, 0)):
			self.assertEqual(pages.render(files.pdf(["x"])), ((), 0, pages.UNREADABLE))


class TestRenderImage(TestCase):
	def test_a_large_image_is_made_smaller(self):
		result = pages.render(image_file((4000, 1000)))
		self.assertEqual((result.reason, result.total, len(result.images), result.capped), ("", 1, 1, False))
		self.assertEqual(decoded(result.images[0]).size, (2000, 500))

	def test_a_small_image_is_not_enlarged(self):
		self.assertEqual(decoded(pages.render(image_file((300, 200))).images[0]).size, (300, 200))

	def test_a_very_thin_image_keeps_a_pixel(self):
		self.assertEqual(decoded(pages.render(image_file((20000, 1))).images[0]).size, (2000, 1))

	def test_the_formats_of_a_scan_are_read(self):
		for form in ("JPEG", "WEBP"):
			result = pages.render(image_file((50, 40), form=form))
			self.assertEqual((result.reason, len(result.images)), ("", 1), form)

	def test_a_photo_that_carries_further_pictures_is_read_as_its_first(self):
		buffer = io.BytesIO()
		photo, preview = Image.new("RGB", (60, 40), "red"), Image.new("RGB", (6, 4), "blue")
		photo.save(buffer, "MPO", save_all=True, append_images=[preview])
		content = buffer.getvalue()
		self.assertTrue(content.startswith(b"\xff\xd8\xff"))
		result = pages.render(content)
		self.assertEqual((result.reason, result.total, len(result.images)), ("", 1, 1))
		self.assertEqual(decoded(result.images[0]).size, (60, 40))

	def test_a_photo_taken_sideways_is_turned_as_its_orientation_says(self):
		photo = Image.new("RGB", (60, 40), "red")
		photo.paste("blue", (0, 0, 30, 40))
		exif = Image.Exif()
		exif[0x0112] = 6
		buffer = io.BytesIO()
		photo.save(buffer, "JPEG", exif=exif)
		for long_edge, size in ((pages.LONG_EDGE, (40, 60)), (30, (20, 30))):
			with self.subTest(long_edge=long_edge):
				page = decoded(pages.render(buffer.getvalue(), long_edge).images[0])
				self.assertEqual(page.size, size)
				top, bottom = page.getpixel((10, 2)), page.getpixel((10, size[1] - 3))
				self.assertGreater(top[2], top[0])
				self.assertGreater(bottom[0], bottom[2])

	def test_a_photo_whose_orientation_cannot_be_read_is_taken_as_it_is(self):
		buffer = io.BytesIO()
		Image.new("RGB", (60, 40), "red").save(buffer, "JPEG", exif=b"Exif\x00\x00broken")
		result = pages.render(buffer.getvalue())
		self.assertEqual((result.reason, decoded(result.images[0]).size), ("", (60, 40)))
		with mock.patch.object(pages.ImageOps, "exif_transpose", side_effect=struct.error("short")):
			result = pages.render(buffer.getvalue())
		self.assertEqual((result.reason, decoded(result.images[0]).size), ("", (60, 40)))

	def test_transparency_becomes_white(self):
		for mode, colour in (("RGBA", (0, 0, 0, 0)), ("LA", (0, 0))):
			image = decoded(pages.render(image_file((10, 10), mode=mode, colour=colour)).images[0])
			self.assertEqual(image.getpixel((5, 5)), (255, 255, 255), mode)
		palette = decoded(pages.render(image_file((10, 10), mode="P")).images[0])
		self.assertEqual(palette.mode, "RGB")

	def test_a_grey_image_becomes_colour(self):
		self.assertEqual(decoded(pages.render(image_file((10, 10), mode="L")).images[0]).mode, "RGB")

	def test_another_image_format_is_no_document(self):
		self.assertEqual(pages.render(image_file((10, 10), form="GIF")), ((), 0, pages.NOT_A_DOCUMENT))

	def test_bytes_that_are_no_document(self):
		self.assertEqual(pages.render(b"hello"), ((), 0, pages.NOT_A_DOCUMENT))

	def test_an_image_that_is_too_large_to_decode_is_no_document(self):
		with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 10):
			self.assertEqual(pages.render(image_file((100, 100))), ((), 0, pages.NOT_A_DOCUMENT))

	def test_a_truncated_image_is_unreadable(self):
		self.assertEqual(pages.render(image_file((400, 400), form="JPEG")[:300]), ((), 0, pages.UNREADABLE))

	def test_a_file_above_the_limit_is_not_rendered(self):
		with mock.patch.object(pages, "MAX_BYTES", 10):
			self.assertEqual(pages.render(image_file((10, 10))), ((), 0, pages.TOO_LARGE))


class TestOtherSize(TestCase):
	def test_a_page_may_be_rendered_at_another_long_edge(self):
		self.assertLess(pages.AGAIN_LONG_EDGE, pages.LONG_EDGE)
		document = files.pdf(["Rechnung"])
		again = pages.render(document, pages.AGAIN_LONG_EDGE)
		self.assertEqual(max(decoded(again.images[0]).size), pages.AGAIN_LONG_EDGE)
		self.assertEqual(max(decoded(pages.render(document).images[0]).size), pages.LONG_EDGE)
		self.assertNotEqual(again.images, pages.render(document).images)
		self.assertEqual(max(decoded(pages.render(image_file((3000, 1000)), 1600).images[0]).size), 1600)


class TestDeclaration(TestCase):
	def test_the_renderer_is_declared_with_the_exact_version_the_tests_use(self):
		root = Path(__file__).resolve().parents[2]
		declared = [
			line
			for line in tomllib.loads((root / "pyproject.toml").read_text())["project"]["dependencies"]
			if line.startswith("pypdfium2")
		]
		pinned = [
			line.strip()
			for line in (root / "requirements-dev.txt").read_text().splitlines()
			if line.startswith("pypdfium2==")
		]
		self.assertEqual(declared, pinned)
		self.assertEqual(pinned, [f"pypdfium2=={pages.pypdfium2.version.PYPDFIUM_INFO.version}"])
