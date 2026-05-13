"""Monolithic text extraction from Indeed job descriptions."""

from html.parser import HTMLParser


class DescriptionParser(HTMLParser):
	def __init__(self):
		super().__init__()
		self.in_target = False
		self.skip_depth = 0
		self.result_html = []
		self.result_text = []

	def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
		if not self.in_target:
			if tag == "div" and any(
				a[0] == "id" and "jobDescriptionText" in (a[1] or "") for a in attrs
			):
				self.in_target = True
				self.skip_depth = 0
			self.result_html.append(f"<{tag}>")
			return
		if tag in ("script", "style", "button", "nav", "footer"):
			self.skip_depth += 1
		self.result_html.append(f"<{tag}>")

	def handle_endtag(self, tag: str):
		if not self.in_target:
			self.result_html.append(f"</{tag}>")
			return
		if tag in ("script", "style", "button", "nav", "footer"):
			self.skip_depth = max(0, self.skip_depth - 1)
		self.result_html.append(f"</{tag}>")
		if self.in_target and tag == "div" and self.skip_depth == 0:
			self.in_target = False

	def handle_data(self, data: str):
		if self.in_target and self.skip_depth == 0:
			self.result_text.append(data)
		if not self.in_target:
			self.result_html.append(data)


def extract_description_section(html: str) -> tuple[str, str]:
	"""Extract raw HTML and text from job description."""
	parser = DescriptionParser()
	parser.feed(html)
	return "".join(parser.result_html), "\n".join(parser.result_text)
