from w3lib.encoding import http_content_type_encoding


def test_a_header_that_came_twice():
    header = "text/html; charset=utf-8, text/html"

    assert http_content_type_encoding(header) == "utf-8"
