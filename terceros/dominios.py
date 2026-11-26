"""Dominios de correo genéricos: los de los servicios de correo gratuito y de los operadores
de telecomunicaciones. Un correo de estos no dice en qué empresa trabaja la persona, así que
nunca sirve para proponer la empresa de un contacto (terceros/importar.py).

Es el único sitio donde está la lista. Se guarda como huellas SHA-256 del dominio en minúsculas
(el proyecto no nombra productos ni empresas de terceros). Para añadir uno:

    python -c "import hashlib; print(hashlib.sha256(b'dominio.example').hexdigest())"

y se pega la huella en HUELLAS. Sin Django.
"""

import hashlib

HUELLAS = frozenset({
    "06ae6b52ed986ed5349967715ae18b67f83e52e67984ab7e0b2b5404a7ef8cf2",
    "14e0dae7a689043f6427ca7c596e09b4045b6b5711a3ccc9707ad86ee18dc34e",
    "1586cb5ffaafa268b3a61f3adc46974f9813ec939eb88028d74b39d4c53ba2cc",
    "1baa7744436f3b540c3e37feb153d52f480ffaa355a94458d1774a6a7c967b80",
    "1cb285c1b6dc6aee4189b73610c3d84def3fe29acd31abc5dbdd4e17cac57f69",
    "325eea16a209ea65f76318801fca32f645800c17d54a533fe2352fe5fb96d835",
    "38c27a992c92962e3fd29745068f717c49010f289e068f122856baba39375fd2",
    "3e2ae79c33547fe9e8c159276ef409a2140d527f75c0646d3f076b27512b6cdd",
    "3e56eeb5e04e0be4c151a30744978cee68f0fbdc021f98f96993c0c1c040a74c",
    "48bf93ce6376a67021edeff13584235b852ec01e188e65151fcd71f3ecfc8bcf",
    "591bfe88c880df9685d3e298cac2271681a78e017441426ae3d5bd6c73cd3db7",
    "6d68f4a39a2fd8690c645c4992eb6944590586b7387c0650960d6ceb487ade9b",
    "7795a0faae5ae2c8e3459b0e1cdedd1e7f4be67ceb002ed0d93605b0a9fe427e",
    "78dff0d5911f93ec1d5e1903ee0cb9c912a03fd5327a21fec6b69bdc8b066254",
    "8304152effb3d856f0d1ece1645b52538121cd5630bae462e3f996881622f8a3",
    "98094d8ac24edb4cd7d642d498b69567d7ff20f8d68e279b4b02606587b3725e",
    "98e9e698e2c8d371cd1213d96bea7d1dc688c5498a8745ad05910c696ec59d51",
    "a259c2b50d785080f8be7f17caf8156c8d18f47edbaf518fa6f59f29cd28f15c",
    "b33960790a6de22ca95a61c6d1310b3487304529cb0af6f3e9b80d2e5ddf76b8",
    "bf8579bfa20f6bc3e737c97eb46c897da4701fcf3eff0aaa67bbfeb484907fb3",
    "c22cfa842338a6a38b612b7e816bb209002e20150aabc74067195bdd938f1795",
    "c3b2f6305fe639414879a8e1d152fa887437ad8e93db8656abb54d15d1696e2d",
    "c6194ed8260d3b5de618eafccea73d25f85743afa413cb393f437693933e7c94",
    "d56965cf21b901859b54754c66f3590a0c97033d4b2de5dfeebaff66989606ed",
    "d7fd30b1a7406abeddc6fe6497d3865009f9b86101ab2f9aae0bf9b9683bcebd",
    "e0ce803e1737b83124ab484ca8784a9d2126f04143c82569a72677c8d62a3d68",
    "e4a000438535d16701b57546646ac2284c4115a156212a4a82c73d13a673046c",
    "f04e6dcd272bc2a4dbe6cb39604d515ae5e3b0126bd0c169d6704fa7beae6840",
    "f3e1ce41e28266ce50fb2bbf09b2155a4d8de6d38a62e0c297ab9d7e0de5b3ae",
    "f81e0a262b0f3b39ec26b0a510c71ccd8612d26943abe338e13f77f3ab1a1a59",
    "f847386b0fb0e44f2e7c00d5accda4ab356cb2a6f28e229ff54806cfebd15ce8",
    "fb1a8477d681c97d362a21f01ddc0e723b34ea34863b46f4da443f93f0da8403",
})  # fmt: skip


def huella(dominio: str) -> str:
    return hashlib.sha256((dominio or "").strip().lower().encode()).hexdigest()


def es_generico(dominio: str) -> bool:
    """¿Es un dominio de correo genérico? También sus subdominios («correo.x» si «x» lo es)."""
    partes = (dominio or "").strip().lower().split(".")
    return any(huella(".".join(partes[i:])) in HUELLAS for i in range(len(partes) - 1))
