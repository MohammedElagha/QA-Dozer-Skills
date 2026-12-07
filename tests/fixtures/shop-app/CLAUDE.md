# Shop app (QADozer evaluation fixture)

- Business logic lives in `shop/` modules; `shop/api.py` only parses input and formats output.
- Money is integer cents.
- Security policy: never log customer emails, card data or discount codes.
- Tests: `python3 -m unittest discover -s tests -q`
