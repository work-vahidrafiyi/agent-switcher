import sys

from agent_switcher.core.updater import run_update_helper


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test-https"]:
        import ssl
        from urllib.request import HTTPSHandler, ProxyHandler, build_opener

        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa

        ssl.create_default_context()
        opener = build_opener(ProxyHandler({}))
        if not any(isinstance(handler, HTTPSHandler) for handler in opener.handlers):
            raise SystemExit("HTTPS handler is unavailable")
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        token = jwt.encode({"sub": "smoke-test"}, key, algorithm="RS256")
        if jwt.decode(token, key.public_key(), algorithms=["RS256"])["sub"] != "smoke-test":
            raise SystemExit("ChatGPT identity verification is unavailable")
        raise SystemExit(0)
    helper_result = run_update_helper(sys.argv)
    if helper_result is not None:
        raise SystemExit(helper_result)
    from agent_switcher.gui.app import main

    raise SystemExit(main())
