"""Text extraction from job description containers.

The parser walks the HTML and captures text inside a target container,
identified by a substring match on a specified attribute (``id`` by default).
Indeed uses ``id="jobDescriptionText"``; Rio Vagas uses ``class="entry-content"``.
"""

from html.parser import HTMLParser


_SKIP_TAGS = frozenset({"script", "style", "button", "nav", "footer", "form", "aside"})


class DescriptionParser(HTMLParser):
	"""Extract plain text from a target container in an HTML document.

	Args:
		container_id: Substring to match against the target attribute value.
		match_attr: HTML attribute to match (``"id"`` or ``"class"``).
		skip_classes: CSS class substrings whose elements have text suppressed.
	"""

	def __init__(
		self,
		container_id: str = "jobDescriptionText",
		match_attr: str = "id",
		skip_classes: frozenset[str] | None = None,
	):
		super().__init__()
		self._container_id = container_id
		self._match_attr = match_attr
		self._skip_classes = skip_classes or frozenset()
		self.in_target = False
		self.skip_depth = 0
		self._div_depth = 0
		self._skip_stack: list[bool] = []
		self.result_html: list[str] = []
		self.result_text: list[str] = []

	def _matches_container(self, attrs: list[tuple[str, str | None]]) -> bool:
		"""Check if the element has the target container attribute value."""
		for attr_name, attr_value in attrs:
			if attr_name == self._match_attr and self._container_id in (attr_value or ""):
				return True
		return False

	def _has_skip_class(self, attrs: list[tuple[str, str | None]]) -> bool:
		"""Check if the element has any of the skip CSS classes."""
		if not self._skip_classes:
			return False
		for attr_name, attr_value in attrs:
			if attr_name == "class" and attr_value:
				element_classes = set(attr_value.split())
				if self._skip_classes & element_classes:
					return True
		return False

	def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
		if not self.in_target:
			if tag == "div" and self._matches_container(attrs):
				self.in_target = True
				self.skip_depth = 0
				self._div_depth = 1
			self.result_html.append(f"<{tag}>")
			return
		# Inside target: track div nesting depth for proper exit.
		if tag == "div":
			self._div_depth += 1
		# Suppress text from skip tags and elements with skip classes.
		should_skip = tag in _SKIP_TAGS or self._has_skip_class(attrs)
		if should_skip:
			self.skip_depth += 1
		self._skip_stack.append(should_skip)
		self.result_html.append(f"<{tag}>")

	def handle_endtag(self, tag: str):
		if not self.in_target:
			self.result_html.append(f"</{tag}>")
			return
		# Pop the skip state for this element and decrement skip_depth if needed.
		if self._skip_stack and self._skip_stack.pop():
			self.skip_depth = max(0, self.skip_depth - 1)
		# Exit target only when the outermost div closes.
		if tag == "div":
			self._div_depth -= 1
			if self._div_depth == 0:
				self.in_target = False
		self.result_html.append(f"</{tag}>")

	def handle_data(self, data: str):
		if self.in_target and self.skip_depth == 0:
			self.result_text.append(data)
		if not self.in_target:
			self.result_html.append(data)


class TextExtractor(HTMLParser):
	"""Collect all text content from an HTML document, ignoring tags.

	Unlike ``DescriptionParser`` (which only captures text inside a matched
	container), this extracts text from the whole document — used for bare
	HTML fragments that have no target container (e.g. an RSS ``<description>``).
	"""

	def __init__(self) -> None:
		super().__init__()
		self.result_text: list[str] = []

	def handle_data(self, data: str) -> None:
		self.result_text.append(data)


def html_to_text(html: str) -> str:
	"""Strip HTML to plain text, joining text nodes with newlines.

	Tags are dropped and their text content is preserved. Leading/trailing
	whitespace is trimmed. This is the single plain-text normalizer shared by
	both the full detail extraction and the truncated feed preview.
	"""
	parser = TextExtractor()
	parser.feed(html)
	return "\n".join(parser.result_text).strip()


def extract_description_section(
	html: str,
	container_id: str = "jobDescriptionText",
	match_attr: str = "id",
	skip_classes: frozenset[str] | None = None,
) -> tuple[str, str]:
	"""Extract raw HTML and text from a job description container."""
	parser = DescriptionParser(
		container_id=container_id,
		match_attr=match_attr,
		skip_classes=skip_classes,
	)
	parser.feed(html)
	return "".join(parser.result_html), "\n".join(parser.result_text)
