"""YouTube video IDs and map start offsets in seconds by replay SHA-256.

Offsets include a short lead-in where available. Map order in edited casts can differ
from replay file order. Do not assign a series link to all games in a match.
"""

YOUTUBE = {
    # WCS Global Finals 2016 · ByuN vs Dark · King Sejong Station (game 5).
    # The broadcast stays on the stage for the first seconds of this map.
    "ae7e4d9b863e2e379b2777f6e804381c9d2114248c09dc2d993ed1671e3f3076": ("c2IlcS7AHxM", 3640),
    # dallas25 · Maru vs herO
    "b6b18c77cc6a9d36e442da202a78c02d4f0cea055a23fff6ec542fc77f493670": ("DnxvB6kr5eQ", 2140),
    "2118710eb4a970d745f22acdfe87f912526efbcaa7f21247d696f1359986560c": ("DnxvB6kr5eQ", 3110),
    "dc0640ba9236b0855bb7de5e7ef20ee9620d3171cc9e70b008cf25cf9c769cbe": ("DnxvB6kr5eQ", 3660),
    "a844863988976d994284c67ba2a119a370f5e5f83dd906549869a2015dc08808": ("DnxvB6kr5eQ", 4370),
    "c62b19349cefc99380db0a6e9fbb2cb717adde7bab0abea68ca5939cc070faa3": ("DnxvB6kr5eQ", 4970),
    # dallas25 · Classic vs Maru
    "9a0030552311f172800a3dfd1f7c5d248bee2b0777e553f3d4a21153d7c1518f": ("DnxvB6kr5eQ", 20290),
    "ca5e4c0cce6f5530fa8e83b7099afa6869e4e1ef52122a36c3df389cc6db1a27": ("DnxvB6kr5eQ", 20890),
    "6a88420112aec5c16848ea2d5c18852ca9d9b73d2b2a4ced2b6f5a63894d2a11": ("DnxvB6kr5eQ", 21990),
    "1205b0f30219ba616f4747dd011809c1808f56f3394b9b4e8119506f97bd8d06": ("DnxvB6kr5eQ", 22990),
    # dallas25 · FalconsSolar vs Maru
    "665b1d264c7ea18eec9a3951133182b994757c9a3d6c622552b3874b34e7cf93": ("DnxvB6kr5eQ", 25720),
    "a93085b14b759ad88a0b02f107682a692520ee7f75673da3dd7a1f54048ab679": ("DnxvB6kr5eQ", 26820),
    "a9416e9aa94c81d678070badb41fe5a1f24e2506b4fc04fea4f14d4fc7766d90": ("DnxvB6kr5eQ", 28230),
    "27d3ac8a0e451c579a0a4d8ad6438a45d15dbc79c7b0aff9f89627a289ed23b3": ("DnxvB6kr5eQ", 28990),
    "caeb4edace2c58b2b3c8dbb0c12bdc196d01135892ae35f46edee8e85aa07f95": ("DnxvB6kr5eQ", 29760),
    # dallas25 · Clem vs SHIN
    "d0570cd23deff05d4ff06c6c9184e8bc65b2d1c32ee951698643e2437928b87b": ("n56Len3aqWk", 27290),
    "551f3311d351c8c1c48c2fe0f01cbb98a77301034349b33ead873bd0ce6af08c": ("n56Len3aqWk", 28150),
    "b0adaea2bf176e7c0dda2579c8d2ef29f7174a95760fa8c180c3620222c13417": ("n56Len3aqWk", 28770),
    "10b527a5acc32669eb5a85a26664826adf886c75fdffd5d91645c4a208e439bf": ("n56Len3aqWk", 31040),
    # ewc24 · Maru vs Spirit
    "33987ae395ac2cb7521415c9b96b4e3b32a29dfbc70e6b7043cf3601f135fd93": ("-26SrDdYS9E", 2800),
    "491e18574e5fd72e2fcf29cc4685cfa2aaa757b3de198b7dcd401668eabe1397": ("-26SrDdYS9E", 4090),
    "43de8f4dc1a19cc9b130bff765adc23844dfcfd16c16fc8b93f348e8593e3e23": ("-26SrDdYS9E", 4790),
    # ewc24 · Astrea vs GuMiho
    "648733d49232b3ef1330fd9e1718a3a434c9c94be25e440a33f403ae9ed16636": ("-26SrDdYS9E", 12330),
    "b8e5be3a4929d3705b54fe5013632b468ce3052067865a505f76581adfcf7943": ("-26SrDdYS9E", 13820),
    "0daf44dcd778a0042cb40d3ffa958a60735f494b3ae041f58716ec3abf79830d": ("-26SrDdYS9E", 14360),
    "9f4dc9980d1b82bb4ffe1a77e269effb6be3208cba7afa32fd50c0da51587e78": ("-26SrDdYS9E", 15800),
    "4232c206744839542559ef1bd42d9c5247b509625176e2e7d91fc90d7a4ab8c5": ("-26SrDdYS9E", 16290),
    # ewc24 · Dark vs HeroMarine
    "68586dd8d82ce4f0fabeaac2a2f5747f473765dcc99131277c879241c609a5ab": ("-26SrDdYS9E", 18290),
    "34c0997acf3e2bb5e15040acfdc968a7faa50e8e5925455d22662e80127b2ce9": ("-26SrDdYS9E", 19180),
    "be99e6083bd824779c2e29a1edc0a03e3d8a4a1181f5caacb0ac966c28d7f87d": ("-26SrDdYS9E", 19940),
    # ewc24 · Coffee vs Serral
    "cdbeef311ed8a344ace4404911b8280c35ded263a3be78a5134e61d7b8d11558": ("-26SrDdYS9E", 21320),
    "e102ce39704045fd95bf4d9a4e720ffb47cb8b24c26911d4ec26f0ee0f8a24ae": ("-26SrDdYS9E", 22000),
    "f1b592d9ab79cd1adea9e5f1d86a367c0a71d886c455f489d907d8c790d52445": ("-26SrDdYS9E", 22850),
    # ewc24 · Cure vs Reynor
    "d48bcdee8fcfec4dd7e1ffbb8064e34c097988b6f4f00dd4ec5ca0676e9e2ae3": ("-26SrDdYS9E", 29180),
    "909dd72db6179dd62c7401e9d19ed9e7442b2e68f8cadd95d45f693e1e64cbe7": ("-26SrDdYS9E", 30120),
    "6f50f769d055708180a63f0c3d32d425325d4098389345a9eb19b5eb1216dffa": ("-26SrDdYS9E", 30910),
    "936471f7c5397d232d9df121cf84e22c5b85c986d1e3f850aa58dd14510a6f24": ("-26SrDdYS9E", 31650),
    "e2d151c82041572211063ea468c58661badac9656439ccbcf732db2d3540efb9": ("-26SrDdYS9E", 32430),
    # ewc24 · Classic vs Clem
    "819b60dfba988cc2e958e202bf7edfe79e8c5bdd5ad2318cd51757bf3d3d4793": ("-26SrDdYS9E", 34540),
    "4ed58f52c8be19ce78405a577cef45a8f91486ff6b2077735d519fcebcc27a32": ("-26SrDdYS9E", 35740),
    "98ab1f0f46b3c62b2f4a3fc79001f1777c85f8994e5230e9feecf972647b6f3d": ("-26SrDdYS9E", 36390),
    # ewc24 · Maru vs Serral
    "05c3da2b3b1c82dbd2d2cc9922d3077436997bdad4213ec6a7dc5161fafdba0a": ("0ADl8RYC7p4", 10),
    "d733e9073caec73606fcf0b8e605bb2f26ca822df3c7cafc5d1028c404250bde": ("0ADl8RYC7p4", 450),
    "a91828f3d07132cd3982c58ed6fccabca5a9ae1fe25bd5d8325382eca8df9623": ("0ADl8RYC7p4", 1620),
    "00f06473c81143dfc1300edfe1c13ee9dd57467cfdc95047ea0c6aecf1ad23f1": ("0ADl8RYC7p4", 4080),
    # ewc24 · GuMiho vs herO
    "2f5f91b7175d18b2115a23dc057955450d8a6267d654ba09ce3359688b74cb00": ("3BHqO42GOd4", 0),
    "556875018d6b3ca283f5f9777264358955cb94ca8049700c98451b36148053bd": ("3BHqO42GOd4", 710),
    # ewc24 · Clem vs Reynor
    "345bf0caca587f57dff541e725e8848aa8829753818e0bd89f5eafd21d42c3a6": ("7bqf6MPeEF4", 0),
    "4d69507854a5e10c514e6d40b959f85b4017c4b4dbbac8c4360b608403443e9f": ("7bqf6MPeEF4", 1420),
    "9574b31d919a547be3f6bf7f4be82a02221087d4f84f871a59e67639dfa08fc3": ("7bqf6MPeEF4", 2060),
    "ab3a2a6319b83905e93d9f592f5e2343dcf93d24586507c706df7d696ce652e6": ("7bqf6MPeEF4", 3150),
    "c9c4216dedc85347f453dd0096ff983c5a1dbc36ab7b195b9d35c09de2e0a418": ("7bqf6MPeEF4", 4420),
    # ewc24 · Cure vs SHIN
    "a2027e6dfc5a4593ea676b774298032e35fba895e9bbd678a3cc964cc1655b10": ("84Wdu5Rk6fM", 30),
    "10d5865904ea345d4179f54b3af3972192cc5c357091dea58fc36afbabacb12e": ("84Wdu5Rk6fM", 990),
    "fda7a0ca4979aad36285452d8210c0e3589fcdbbb7fb2f42571bfd80638e7778": ("84Wdu5Rk6fM", 1490),
    # ewc24 · Astrea vs ByuN
    "fac8b1cb13b7c25c33b344cd09f0fb2b1de9fbfefef7f90163fa44347c705776": ("9UFAEfrmFP0", 0),
    "b087e6b37ce9878c09b88617ce083bdd10ed020b2078ef39bfa4a6cb0000f9c2": ("9UFAEfrmFP0", 2060),
    "2fba05115bb493140c804b3411e6b5c44097c98e3f44642c51fa362aa21e286c": ("9UFAEfrmFP0", 2930),
    "35586a037bc4b3072833632871346137f61de487869d23f3992c096692cb8373": ("9UFAEfrmFP0", 4380),
    "48e6e57b1bfa90bffb679c599da948349233c2950069245adcba3a2bedbffe4d": ("9UFAEfrmFP0", 5220),
    # ewc24 · Clem vs Serral
    "dc3fea62f67395d3a09ed95318341f295fcba84673f76b6551922e16cfc70d33": ("CFtpc_y9hds", 0),
    "32e1f96b6b93cdfe18337f76b455ff5b5a7a13706706120afc427db5e1f92a8b": ("CFtpc_y9hds", 690),
    "9d570169be73a8e2d6e9fa3bedcf0a0282786791f095da8ae83cbc441798c344": ("CFtpc_y9hds", 1970),
    "95de5eabfc077e68344c342d1e899a2885b27e8c59c834d6ff930540beb925fe": ("CFtpc_y9hds", 2900),
    "c6c9589efb564899ed7fff2b0e73265d687566dfd153b4a8adf36a6de0690cf6": ("CFtpc_y9hds", 4550),
    # ewc24 · Clem vs herO
    "060d44734a4809c016b7498403e326b2302f395baae32d0f0dc44bb837c6b15a": ("EyTC2VHneIA", 0),
    "bfd1a1fd8a21a4d1a4889193e7386d13b008758db9355b8b37aea14f2d8d73ec": ("EyTC2VHneIA", 950),
    "6bc3099e54f7c271543b784bd2e57b1a6be7f9f481651d969586d01ff8a509ec": ("EyTC2VHneIA", 2470),
    "79cff7fcda8adccdd2ecff173c543c0b816f0ee597001dc77c96d1b3a632ed99": ("EyTC2VHneIA", 3880),
    # ewc24 · Coffee vs Solar
    "7bf3fc2421cfd9b304d9aed4df278906e9fdcf6df2cec43f1c740129e9518ca1": ("JXTiBMYDzjY", 30),
    "74766fea46097365b3e0a6855e86644cd130f2efdd11dfe9cac4b036418a689a": ("JXTiBMYDzjY", 470),
    "95e3e2cdb8349017279206c115c326f4e71a25cc2fedd31cea31cb479f0c1c34": ("JXTiBMYDzjY", 1020),
    # ewc24 · Cure vs herO
    "1295abdc47f2a6e0cca90617a6321b0735d9cafeff7b7d4793a615c451a80abe": ("OpRnZLgUPbk", 410),
    "63fe370ea1b43b89cc25632c6ec899848aba28e6d65a46435632b670f03c4295": ("OpRnZLgUPbk", 1430),
    "f8763ebea3d471c907a482b09541ec27824cd7a6df8699e64a5cf6063dfc9a93": ("OpRnZLgUPbk", 2000),
    "af8a70903ab25fff7be37d6879c84733c05794299308cb8262584e53e4aa3636": ("OpRnZLgUPbk", 3120),
    # ewc24 · Clem vs Serral
    "718a7f7944da73b6ac53b3e900c15118bf29c050ccab4a61d4e06adddc0ddd0c": ("Q-Gqp1_PbIY", 30),
    "528ef69186ffdf87a81e8b57b998ac0db711a76858ca5d23aaf421d90078f85b": ("Q-Gqp1_PbIY", 780),
    "0dcda562ba68a6038d405d0975bf343a9db4825317ac031940c1cab8b63acc18": ("Q-Gqp1_PbIY", 1650),
    # ewc24 · Classic vs Oliveira
    "5a8122fb423285d962abf64ec7a101deb148bbda3b950f430a2b7dd41c8e8a97": ("SSRWu_H7tCg", 10),
    "3fb059f2b2a1116af29e1b3ca91de33a22b8da7e3ff8ba0d1ee6e21661e29375": ("SSRWu_H7tCg", 450),
    "335118d611df39ffc165aaaec35c248492a82099c47a61976e31491495eaa40f": ("SSRWu_H7tCg", 980),
    # ewc24 · Cure vs Maru
    "311d65b024755cc9d3b9067ac7146ba8c33b83876fce0388ea2d68f8e7ecc8f9": ("VePTI8oz7_U", 10),
    "2104ffaf9a709714e8ced501275390bbdab1416002b2b98dd9414b091859f3d5": ("VePTI8oz7_U", 660),
    "3623a11b3bceb4abc13c8a4697e4e52b1114ed4309e7ffead4a03d661d4fa49f": ("VePTI8oz7_U", 1380),
    # ewc24 · ByuN vs Cure
    "64bae85df0ceef833a3566bdb0053da250b948c179916d52f812d40af89deee3": ("XRORVs1UZYw", 0),
    "420b316d226b20e3264b2eeb5db4cc5531d0753576e7e0567c48a93a3dcb7826": ("XRORVs1UZYw", 930),
    # ewc24 · GuMiho vs ShoWTimE
    "4bbf8056f65b0c809213346b2bb3c3315bad9e38818615222bc3b9fc64b4228b": ("a_CUYglDSTw", 10),
    "af8eeef72bcff7a1502e5cb2c43f8ed40be88566d4b657d3eea283ee5250a7e8": ("a_CUYglDSTw", 1970),
    # ewc24 · Cure vs herO
    "fb39a7c83abd34c2a09fad39464f188f8e9ad5e4e014cae584dcfa8ffec3f820": ("bAkifkwXHp0", 10),
    "88b67b3d6b0a565bafd6012efd78da2f1b936a5a466ba2b8c81ed807e98764c5": ("bAkifkwXHp0", 730),
    "ecef2dfef3b76a430230cc3a20bf79c412f1f053718097d59a29bfee1358bbc8": ("bAkifkwXHp0", 1710),
    "f334a18dcd0389f237e2ed16fb28681f114f3a57ec99793f54e101f120052ac6": ("bAkifkwXHp0", 2840),
    # ewc24 · ByuN vs Oliveira
    "89f316ac95f20f0682e2a369dffbe3587cba0930275274b9ffd16786bc3f7c8b": ("ho0jnaniSTc", 10),
    "7cc69ee9b15707d8b05af1cb349fb3eceeb83e0772fdf41ce6dcd027a47246b7": ("ho0jnaniSTc", 1700),
    "d6941391e6438e2a093b77b21fef3f55cfa649b6fdf471ef02635948fdaa924a": ("ho0jnaniSTc", 2780),
    "a9d96d5415741c5b25510f28acbed81f956afb457663cdaa47e7af8f367d7859": ("ho0jnaniSTc", 3780),
    "ed775e2beae3be9710a4c8545aa4ab344c416c1312f5e02bb9f6dff6c55f3f8e": ("ho0jnaniSTc", 4540),
    # ewc24 · ByuN vs Oliveira
    "89b9805d05eaf9b31a7d45009197b3bfb3357a7e1518150c59446ef6de8e99c8": ("iiCQkborPQ4", 12660),
    "8f8b8a0c8d9f09d165587800706bd2f09b0e5f7bf771b562d8c7af79c935e9ce": ("iiCQkborPQ4", 13960),
    "5e5c3b5da1a1a4ecf3143ffffa901386ef1d2996a788a79884480517713de87a": ("iiCQkborPQ4", 14920),
    "4e7abdb397134499ae4cc9b06726ca327f9db7528d4dd73dd6458c1860a7ff7e": ("iiCQkborPQ4", 17370),
    "e93306382faae5bfae78f9b0352fbc8873dcbb97bbacf4125a6d2a2f1e8d974c": ("iiCQkborPQ4", 18270),
    # ewc24 · Maru vs Oliveira
    "eaf9e541c80579b23c0431b28cf80d1e4cbdf381c2a79582364246851eb5f954": ("iiCQkborPQ4", 24100),
    "2dfd8209f42d7252be94adef828c27915cb6597a97e58808c1da8a7e767ef4a9": ("iiCQkborPQ4", 25160),
    "791e7e79be46db11ca38e5dbc2bd573865d75256300271ee2cf42da0d2f700bd": ("iiCQkborPQ4", 26180),
    "087adfd60868ef77c5c032dec87f58718977fcb786df4b01f1cc38431c6620fc": ("iiCQkborPQ4", 27540),
    "dad4683235dfa10d8013c58fae45b134a658cff268bb2fd204aadf212a0f95d3": ("iiCQkborPQ4", 28170),
    # ewc24 · Maru vs Oliveira
    "da9beec84e2a086a090dc1ed424a6847098eedc53954a5bd8c811714a0b24a55": ("j8TVo2cwcKc", 3710),
    "877c7e36f02abeab487a7fd1aa5e65b33af20131484ab5bad4d60894c7262d3a": ("j8TVo2cwcKc", 5050),
    "81a009a72415fdf5660564508aaf9ffb3370a3cb063d223cdb58ddbfa1cd962e": ("j8TVo2cwcKc", 5930),
    # ewc24 · Dark vs Maru
    "abed7cb5b384f84f10bbe4d85295bc44e2cf36101acdb70fe630888930017c42": ("j8TVo2cwcKc", 29300),
    "6f7ce8fb014be650283d1e72e4acc74aeeeaa201c5fd9abf2ae6761f0c287289": ("j8TVo2cwcKc", 29930),
    "a414c7fe1094067feb9670be35b9b5b6c7a31834535d6d754f44ec0d98185146": ("j8TVo2cwcKc", 30970),
    "4c61d4a86052c8cc199a451a250fb9166e9b89f2916b50a3786c8ebf087eb841": ("j8TVo2cwcKc", 31800),
    "bb5aa4894752c3b606ebc108b7411f3e77b683f41b166e847df1975b15c0ddcd": ("j8TVo2cwcKc", 32340),
    # ewc24 · ByuN vs Spirit
    "022fc9d6b1b6eca44121369cc21e82030129f7ff983a1b1606824744abbfeba1": ("thtDj2x2igc", 2970),
    "d670b62f8f704a4f216f46082b9deda6b620eaccab5ff2fba1a44aa9a679b05d": ("thtDj2x2igc", 3350),
    "b9cf567938d1d3cecd4d72df59570e685b5e1d1d2a611c420ee0254154404c16": ("thtDj2x2igc", 3950),
    "6931eb2691d150edc87ba01d32cb7421a032ddc7867de8e6385bf4ee73d48922": ("thtDj2x2igc", 4570),
    # ewc24 · GuMiho vs HeroMarine
    "b63f0189a6b85fd52da95230408742c2ce65bed4c773beaf25638c279b61b66f": ("thtDj2x2igc", 6340),
    "0cdc520924bd53626af4f6518f505ab350aec671da61d42e9ef077be65171648": ("thtDj2x2igc", 8100),
    "4d1d497e3ab1d56bf353f6e052bf02d97648bf5e8fd7371d5f81fc9b840c6da8": ("thtDj2x2igc", 8950),
    "b24e261805719e86b9ab48f4732ce9671806a4906eaf9a90b495a81c6f08e6d9": ("thtDj2x2igc", 9950),
    "f3f9203800e49e23e7137d1d5a2c6d960ed18dda47ce30bec27e2aa5a8466fd2": ("thtDj2x2igc", 11050),
    # ewc24 · Classic vs Cure
    "fe3a2eff4e1d3633a8bd945d929bf73dc9d49522a4846c4c89a0986a013d845b": ("thtDj2x2igc", 15710),
    "4d69a140dcbd560f27581322f0768b623295a56e7c9be6973d69c32abcac7f10": ("thtDj2x2igc", 16720),
    "b56ab4e0611349386db8e3d0baec465160c325c29077e93581c72021954d7a3f": ("thtDj2x2igc", 17670),
    "8a25e9a3778dda9f9a65f04ac8b0b522e4454ea5f92ce9fef38c608d56e0ec4c": ("thtDj2x2igc", 18590),
    "bb3415e6b5848ae521f7ffacc54450523adbe2143b2b43499343ec8b963dcf11": ("thtDj2x2igc", 20060),
    # ewc24 · GuMiho vs Oliveira
    "aa50b9f7f6c398651fa116d940376152fae9ca49dba1612090fa3cbcf2ee6717": ("thtDj2x2igc", 21620),
    "11051cea07d128d6177213a4e68f692aa2ffda23aeb0997ed280cf41d287529f": ("thtDj2x2igc", 22180),
    "0afef2afe01114c94c5b8ce9d5b5868ced25593f0cd7a60d18c75b365f5585e3": ("thtDj2x2igc", 22710),
    "e2883ec3d665d765bcaacb54c97cde839097bf3b5dda961c9def4e8489b847d3": ("thtDj2x2igc", 23790),
    # ewc24 · HeroMarine vs Reynor
    "dda1cddcef69cdf0e90b2ca1f7e8b79e97d7703f6803d670981ed28863860e73": ("tk7AzKnTE98", 10),
    "e11700d0fa0b4bfb3d815fc1d99084a37d7b6ca04153eaabf5735fd705f9093c": ("tk7AzKnTE98", 660),
    # ewc24 · ByuN vs Coffee
    "cb5a6123450b83ec91640864d84079fe31b59a843df0b8cc3f0c8f73eb369d8d": ("v-hXQEcWVgc", 30),
    "7dfb125a80da1fb5a8e4aa81d955fa773cb647ea9ec2e653b84354ee08a8e0e4": ("v-hXQEcWVgc", 570),
    # ewc24 · Spirit vs herO
    "608c6b27fe088b47c282af4c9ae7e435b817ffd6801b0ac953206614cb2909ba": ("xyqPMAL2o_E", 30),
    "4d9325ff6f9d95fa9a750df846294ae365fe50d8973426ef637c0bbfa513c8c8": ("xyqPMAL2o_E", 890),
    # ewc24 · Maru vs Solar
    "a066934428200055a23ba203544a557297aded1061eb54fd99403a0db53a3ccf": ("y9pqL_TTCtc", 10),
    "ea7099f5711f67903ce446c49a6e9073e12f886915ede002d2dc9952974991fe": ("y9pqL_TTCtc", 1760),
    # ewc25 · Maru vs trigger
    "eeccce2f6643bd0b259f5746f2af3c5b88140ea6ae501ef55bced2f66d79ab03": ("HxKFRKELS00", 0),
    "9b596b41ab58fd3e85bd1818a1e8884fd28150e14c166d22ff05f9bdbb445413": ("HxKFRKELS00", 460),
    # ewc25 · ByuN vs Zoun
    "c781068e3777372c49307aa5db57b81660d982e35ca4bebd5a886d5d0cd238e3": ("IhZq9quQ0Lg", 3470),
    "3cf4d469e5fa710030c43b8fbb447f6a561d94d20e3d8b3e8f4c9c0442710f78": ("IhZq9quQ0Lg", 4090),
    "4772850b7126d85e85cc8b9daf87d5b13038a54488c67a108d35c05a139a7644": ("IhZq9quQ0Lg", 5340),
    "6b6426b63aa047a322758297e6abbc3e1c31a32291b01be533c62efd383459c7": ("IhZq9quQ0Lg", 6560),
    # ewc25 · HeroMarine vs Rogue
    "a10b9b07d9df1177a1e3890f80975ead9fb507cefc0976002b558611ad9b96cb": ("IyPcv7ELzxc", 30),
    "d5efd6f288b86a747e78ac060db2474379286e48822c7fc17e198781eb1bb25a": ("IyPcv7ELzxc", 830),
    "897d7ff405359f3498880b783f8d719566ef47c4d031077302553821a9d0bb97": ("IyPcv7ELzxc", 1340),
    # ewc25 · ByuN vs Lambo
    "91ac9de252d1315b1fcfd7185981a3658539c718eeda5c6b4def5c9c51f19567": ("NX7vQimGvCU", 10010),
    "2f0bb01cde81a9b7689719df17622b3d6a27bd9e4cc91260383fa27431337f8c": ("NX7vQimGvCU", 11110),
    "42abbbdae608a7c4d67aad68abe8dbb04333cbd3bc6d687a64cca446b5dca960": ("NX7vQimGvCU", 11410),
    # ewc25 · Cure vs ShoWTimE
    "d93fc85b6117bbd4425b27df257435fd9bd08c782a587c25be34797ecc03f672": ("NX7vQimGvCU", 31480),
    "7d1beadb24617450218ba69b23b6ffb3fb8813934eadcd8d897c09639d401150": ("NX7vQimGvCU", 32230),
    # ewc25 · Classic vs Clem
    "2c848787cbf2e65a83ab2a6cd2c27f87ab44d08f9e2d605cd314660b44d498a0": ("QYVLDo8Hva4", 50),
    "bee828bf028e887ebb02524f6aaf9453572e40f65749b38563b0aad0ec91266d": ("QYVLDo8Hva4", 800),
    "5d9e810a1c47b761b6698ec4321e4a282b1993b7fcf8c6a08d4339467162f38f": ("QYVLDo8Hva4", 2030),
    # ewc25 · Cure vs herO
    "3522906f4c89f4f1aaf3cc4689063538facbc1f61986d2f0ecf87c48e6fe27b4": ("RSOY_xGWaHE", 10),
    "7bcc219701312c9dc8c41752c1bb55a37fd8a1d5fbbb2079bab3ad9377b045bf": ("RSOY_xGWaHE", 790),
    "e4a83d86def4a30cfb353f5b18b1017783ee9631c5662625282164f26d043c10": ("RSOY_xGWaHE", 1810),
    "5bebe50d4bc0cd15d69f0a02cf75f78630ca3755f612f694ccf5be6e562c8496": ("RSOY_xGWaHE", 3350),
    # ewc25 · Cure vs Maru
    "7229037acd3afb167d3da9aa820ecb3860ac22c60e76f9ad252f0653fca5d38a": ("U7nOTpKQbrs", 40),
    "a296d97a7b4b4fc246784c94ff276339147c995e00d238aeae308156af1ce9b0": ("U7nOTpKQbrs", 1430),
    "84ebb4a529cad8cddfe01375e624af0d35575ffecf4d47a08ad2290913e66fae": ("U7nOTpKQbrs", 2180),
    "8ebdba097b6e1da0226bd4e4617c8def4c76c9e45cb12fd1795f8d9743d8cfa4": ("U7nOTpKQbrs", 3440),
    # ewc25 · Astrea vs ByuN
    "3dc74354a5a3878e36ddca58f5c310982467afdd5d370b8b64f2ca272cecb0c1": ("cboc-092BKc", 30),
    "051afada90969e2c1d90841f256556040819b669ab142d61818beb0fa6323057": ("cboc-092BKc", 1230),
    "d8a73d9bb9b930f220a80e2f117acd2805db06ce8f25e19444bb871566617c92": ("cboc-092BKc", 1720),
    # ewc25 · ByuN vs Clem
    "71d4639571e816b0d7bd0f8dccccf797d92de24c13fb3c377b0920e8e12f3c3c": ("g4WFDV6s8D8", 40),
    "6d272289f444c9985c80853f928d5cbecf2d439b904f8985793679d9c01ec687": ("g4WFDV6s8D8", 620),
    # ewc25 · Clem vs Solar
    "80381b642444f5fc340e71b0b2b4f7592de4ebc9eada8634045f7fce53715516": ("k9tUYA6ekNY", 20),
    "34ffb3a6bde9922601772c7cd817ccfa74521e16202091b36d59210d9bee1fbc": ("k9tUYA6ekNY", 990),
    "f959e3a8f19a1607b21fd055ef40c2f247ee47e41b059f643ba4c79f989f125e": ("k9tUYA6ekNY", 1590),
    "5dac8b16d38bae15705ab89caec81784717c9273205a60b7cbf7cdf36d4ff233": ("k9tUYA6ekNY", 2320),
    "41c760d03ba807164f3fb6c27a1b390d81735fec50d65e672a96c70c65d9ea74": ("k9tUYA6ekNY", 3280),
    # ewc25 · HeroMarine vs Lambo
    "6e8a77dc4f368d30b8d8307c0ac8cb245797eb8ef759df137811894b9d568641": ("oKd0cMAwYxg", 30),
    "a421c978cbc4c8f7c5e80b92413518fdeb4e989270b7b1fbe87b6f07e1950328": ("oKd0cMAwYxg", 490),
    "7c6c7d4eb490a53738ccae22fd941d04fe029f546c0cbaf77873756566b3dea1": ("oKd0cMAwYxg", 1400),
    # ewc25 · HeroMarine vs Serral
    "3bec0770b288c22b9de43811ef726619dd3b398a267831822640e6494a67d4ed": ("oWilrBJNX3Y", 40),
    "fe0a12cdf9196d7980398863af7df24d57c12eafee0ef91ff48c34a5493279e7": ("oWilrBJNX3Y", 740),
    # ewc25 · Astrea vs HeroMarine
    "01761acf018a5e2f4922971e3c3481de46400e382fd28211c52b4e72ce88b7f8": ("u_d6K4LKw1Q", 60),
    "1177309f26f9e20bdd69d7684440d19b326d2d62d1fa2a1211fda295711d94d3": ("u_d6K4LKw1Q", 680),
    "37c8c9ec7f6ba7ca214d680c25e09c05fc76f3de1c3eda610275afed5676b94e": ("u_d6K4LKw1Q", 1440),
    # ewc25 · Cure vs Solar
    "85d2c57622cd0c860e3db05e4857e5ed50e7056fe13d37c9c85512bfae991f77": ("ui4To3hMV-U", 16790),
    "62573916dae5a17da95bc755263c90b2e075ad52631af5f8d4f2395e53c5e2ea": ("ui4To3hMV-U", 17560),
    "9ec5aed526ff92474a9861845860f7d223d797ea39573e25acbef0aaa473b23c": ("ui4To3hMV-U", 18450),
    "8115f8ec7f5a06d073cddca13a58e5fbb78abc0bafa8948873ead122395885bc": ("ui4To3hMV-U", 19200),
    # ewc25 · Cure vs Rogue
    "395d43ac28e32825cb673b92752fcc3d6822814c7928e99f3031a7dd889c9ccd": ("vUhe3P6Y-XY", 40),
    "da35c1d7cc399a1c0f14af44964d6631552509fd4d80ec92a733f7394e370748": ("vUhe3P6Y-XY", 830),
    "f27ab92ddbe18483816285c921f43c3dfd30669286f3a584c264024e58e13085": ("vUhe3P6Y-XY", 1520),
    # ewc25 · Maru vs Reynor
    "8261a28598539eba224e6dcd38d495c6c18afbd9738595aba54684d50b0c102c": ("v_T4clveMX8", 40),
    "c14ed949cfe158d47a8b7a1cad3dadc7a248f6b043f2c3b87b36ddefe0fa9697": ("v_T4clveMX8", 820),
    "673af1f2eec16982de1188011442b20677b05b1f127e778c8a2ccc6b2ecb35b6": ("v_T4clveMX8", 2700),
    "fcc94b78680d17c4e8f25d1fdc27886bad2032d9d4a88e5c415ca814d0611203": ("v_T4clveMX8", 3580),
    "e2def6928773edfeb5396b84de5d22092f8cbb0cdc6e3f28cf23cb5617e05e20": ("v_T4clveMX8", 5140),
    # ewc25 · Cure vs Serral
    "421265966aed409c10a82b3d942d3e302c99c3017b7d49be3c5bc028acdb5523": ("wRZ2Yz2zQhc", 30),
    "171ecd51dbd23f3039aa786f22ac427574e47f6016e838dd25edb6c71d9e2b07": ("wRZ2Yz2zQhc", 1070),
    "4ed025f5555b54f89cea3526409b7aaf36ff83eac15ec3f5eafb566cd1f1ab6e": ("wRZ2Yz2zQhc", 2500),
    "c064d1de5a9f0c2cd482366e86c7f730a968bdd569006fa7546f6237eb09fa16": ("wRZ2Yz2zQhc", 4290),
    # ewc25 · HeroMarine vs Lambo
    "e644ba47cad7a802d63652308b8e156603951368f46544c370d9da86e2207ffc": ("wr2Eg4Srcoc", 30),
    "475dd6bbb105c7ecd6bf4d3f80ca2ef74504ab8851d5b87966cdb87adfb0b736": ("wr2Eg4Srcoc", 790),
    # hangzhou26 · Maru vs Reynor
    "023119b2641f848622e078b5014abb638b29172cde039cb7318326d932608b34": ("7SzvnICxoaA", 0),
    "2e473905b16be61a7ed231e67674acc0115466c5b880a67706a278b0c675e121": ("7SzvnICxoaA", 1960),
    "e11c711b9f196146f78517cbf6a50e6cbc67ad30ebcf0c69677f1038534f67b7": ("7SzvnICxoaA", 2980),
    "f46fb53a997a417f93246b0973ad69f0199583874da948816a65b917fcfbd5c3": ("7SzvnICxoaA", 3420),
    "2a227140e9eb2ee3461ef7afb7514f37c1ad73d1189121e45036b0fd0d4d2093": ("7SzvnICxoaA", 5000),
    # hangzhou26 · Clem vs Reynor
    "3fc7741e8971fdb89082e7b0749ab655b3aad0e27a5b08668e5182ba67df7781": ("SqQnk4vSzSo", 50),
    "2f3b42852045260df0acaedec7d52c2207666562458c512da8e94d54fb4980b3": ("SqQnk4vSzSo", 810),
    "3e54f823dd72ab84286c172edec90c97372c3e287a14cf625fc37a6bdc23cdee": ("SqQnk4vSzSo", 1520),
    "218414cef70c25893b489bd45b3b83c212c677309b1f02ab6c448d37609c1c59": ("SqQnk4vSzSo", 2460),
    "e16b8a02fe347034a8cdf7d7b740ee41331f8ee42b1c3d1f5241463acfac55aa": ("SqQnk4vSzSo", 3340),
    # hangzhou26 · Classic vs Clem
    "96e312000133abdcf9f868c1ab31684fe57dae1d7ce833ffe51bbd2d2ade0583": ("kj4Du-YKJIM", 0),
    "6a991c84ce5f7454bd2871508b16106327c7685da4fd900c7057ed4cfdde1bc9": ("kj4Du-YKJIM", 1150),
    "994d07426d26f60cdfdb940885ab4d626dfe7c26ae917f2b7d2f0c61fa85042d": ("kj4Du-YKJIM", 1790),
    "f3cb3015532d614648168b5053b23d96768abf50abc77f45c3a3bbf22e79c1b7": ("kj4Du-YKJIM", 2480),
    # hsc28 · Clem vs Lambo · Ruby Rock, Tourmaline, 10000 Feet (CranKy Ducklings)
    "e66a036fe7b14f108405a810525ce400a64f8f974d45d7b5e5bffab62fb71359": ("57PogIt1GMQ", 36),
    "d7fe439046273d411b52caf115843340e42ee1e8a5d63e9ffa896c749786b258": ("57PogIt1GMQ", 1210),
    "c5795485fe456a4fae0ca4acf3d3597b26d58d91ab5e41e0339f4d6af2c05546": ("57PogIt1GMQ", 1696),
    # hsc28 · HeroMarine vs Zoun
    "e62bc836c2ffbc3f8210180e873420edc9efbe0aa64fb4d636998ad10c8a5d6f": ("zKCom6YPouA", 7090),
    "47210c03cf0b30f4fd2fefd421e6235c0488812b8ec3de0e4560c4e3c0f2bdd1": ("zKCom6YPouA", 8360),
    "f90a5b550cf255e58a5f6e90b9d70f80453a44be6fb85c030e0a088de306cad0": ("zKCom6YPouA", 8910),
    "e31576cd9659391bc9b7ca135a3e540c9cbb4a57843fe09aa4faec8524e416c3": ("zKCom6YPouA", 10560),
    "13701b402bd7d7df6f4b213bc08a4f97f9c61b50e1d92e2f90fa3176a5327d99": ("zKCom6YPouA", 11580),
    # hsc28 · Clem vs Serral
    "7145b62610bc681eb70ca5c07133387de1885de2f63fa15977b3e98f6d686276": ("zKCom6YPouA", 13180),
    "5b94c19e65e4bbe4232126a38a8170469aecee8f33dd8c3dd692aabb0c0fd68c": ("zKCom6YPouA", 13920),
    "df0bfde4e91a639633abfd78958def7e8581b5c765881eb6c39f2beedc571600": ("zKCom6YPouA", 14650),
    # hsc28 · HeroMarine vs ShoWTimE
    "57505d975d6de7f0ab49cf9fcdf952acdc3aae71d85ca9813cdc58d21b1c69ed": ("zKCom6YPouA", 16800),
    "3f8c93512ce9b3cd75d8fcf98223479a2632c3408c53059b2a2f141ebb1689bf": ("zKCom6YPouA", 17670),
    "9a27363f63b865488e69ec8a4bb7afd0e4b9544f88a2df69dd3b22c900ce0060": ("zKCom6YPouA", 18670),
    # hsc28 · HeroMarine vs Serral
    "83a05b7494551906511a3d820219201c0455f6d5f2014c8bfbf65575260931c3": ("zKCom6YPouA", 20900),
    "d476d8a4f087b2a47e8ab505f31367a951dc09b0890fdae16e5c8e2a25f7d873": ("zKCom6YPouA", 21700),
    "e22e7cbb693cdb955f9c85591541415d4b2150eba3eed9e98f784106678ca6d4": ("zKCom6YPouA", 22250),
    "bc62710191d8a55a30743f949ddf01e6517c04dde2fa87e8c139e54e8fb1aedc": ("zKCom6YPouA", 23720),
    "513157b37e6844e903f955129d99943f2a9130c3952717dc1f478f9cfbdbec17": ("zKCom6YPouA", 25550),
    # hsc28 · Clem vs ShoWTimE
    "a1f3dc1f9a2e87abcea14f80674962c5b247f3354b7decab201641a8f41801ec": ("zKCom6YPouA", 27340),
    "28da4c7f3c006f83a344b6d384a4e9f2a6f88cd9e308ce4f5acb6f07ea7f3652": ("zKCom6YPouA", 27820),
    "560363a33fd3bd7e00ee2ac80f93e6ad5f44a9f47ce58da82aae5e5af54997bd": ("zKCom6YPouA", 28410),
    "770bead575f07eb6d2dd24b29ab39386010313150bb9a5594125b595a1e7dc15": ("zKCom6YPouA", 28870),
    # hsc28 · HeroMarine vs ShoWTimE
    "1c9233c93d80e9f1db6e3447187643467f7794cfdddef856dc286c137177311e": ("zKCom6YPouA", 30650),
    "9fff14eb402b8f33341cefaf7afd1e8ec4ed22f9feb7972584cb026456914764": ("zKCom6YPouA", 31500),
    "6d4fde3254585ab378fea3765c80c32b0d57978e067f35107efe982ec30ff89d": ("zKCom6YPouA", 32330),
    "68e589c89b4515c5f978bfefbb5719d03b63584e17ae2585aff7d53d825a24a9": ("zKCom6YPouA", 32800),
    # hsc28 · Clem vs ShoWTimE
    "561c0070af1004f7138fe62b7a98d909888daf9822582fd53656345b01779efb": ("zKCom6YPouA", 39360),
    "94aa425dc6c7b926640bc10877e0c35f7ef6bccdef39fcf384fc50109a2fc97a": ("zKCom6YPouA", 40160),
    "708235dfa68e46e8bb62ac4b7a3e97f5e8757e181d0dd2f5a98ebc402af6dcfe": ("zKCom6YPouA", 41620),
    "e9d97f3e3b137947e22a2b5be26a8c896a4d1243512ce5ce76fdbb6d1b4011cf": ("zKCom6YPouA", 42070),
    # hsc29 · Clem vs Krystianer
    "0577070fa61b32aae89ee2c45ce7b30994f83ddea44005318ba989e6ceefca8a": ("694mhxfUR8Q", 6940),
    "e78f5fc810985e227a2f1cb64a29b97621609e29f91b54436ed8a2a541bfa017": ("694mhxfUR8Q", 7830),
    # hsc29 · Clem vs Lambo
    "1da198884b77de6a98485510a3318920ac54bfc8f513e88f3f9b3770e4ec958b": ("694mhxfUR8Q", 12930),
    "ea181ffd108ee6f4998db79f0a1a2326aa44148a60fe0834ebf51f9800f1cd1c": ("694mhxfUR8Q", 13880),
    "d3c4d890f3f45547d01be9f4cafc12644f114a887ca3d8c57cc353fbce5911f2": ("694mhxfUR8Q", 15070),
    # hsc29 · Clem vs Reynor
    "43795db4d3b30356c8330775e30b74a329bcee1652c6e95d85220bc68b42a53f": ("694mhxfUR8Q", 21650),
    "f38304fc91469cd372610426c056f4c82584411366687d04bc333708eb2d9b97": ("694mhxfUR8Q", 22640),
    "7b3a3a29776a275878d1b7dab01c4d3bd6cfc2acac93e56b82d75bdd504df587": ("694mhxfUR8Q", 23820),
    "563c14dbc733b5fc3abbb3279cb09b6fc35624ca185e84cb909652450a08b3ec": ("694mhxfUR8Q", 25190),
    "81ec89d9e5834d6a2beb7abe31e284aa6c2e7592d3fcdc04fe483083e96319a6": ("694mhxfUR8Q", 26590),
    # hsc29 · Clem vs Serral
    "27bc4bf63f25426e3ee0bbde821bdd44d8bbc9e1dec440d593e8938df6bbc0f1": ("694mhxfUR8Q", 37340),
    "701b26db11c26930912099523e32912c5d5da3c0cebb6d0859bfe52c96e30952": ("694mhxfUR8Q", 37890),
    "6e72189edd5dfb7d6eb046f1666c387f345b277baa779da3791ee0678c8aa41d": ("694mhxfUR8Q", 39770),
    "05682d2909ab211703476c40e8192f78dfedc7e132c3283903658211677fc8a0": ("694mhxfUR8Q", 41140),
    # hsc29 · Clem vs Serral
    "bb18e012470ef968088e5a826c0e38d80b1d693910136bdc8ceb95b52aa69f60": ("Lo48yEbRcmk", 5920),
    "2c8a73e7ebe7e15eb648b317efd3f6ef8407fbbca1ed47eb9e8df4cbc349f267": ("Lo48yEbRcmk", 6330),
    # kat24 · Cure vs Maru
    "ffd5d07b7e285afc22da90e8aa4d548f94a999eb8f076ff1f840b2543db263d2": ("1OwtRmfWEIE", 20),
    "20a9df0673038815382d485c33956efb823562aea18b16c5c9d4788ebb8e4595": ("1OwtRmfWEIE", 1320),
    "36de54afaf8188610e539fc6ebb6a9361b7ddee76c1d288a008dca8618946ffe": ("1OwtRmfWEIE", 2110),
    # kat24 · Maru vs Serral
    "2176576628613a0c9fa7e5416dceda8e8e4bd1d8413257bd564c5bca2b18ef26": ("C0O7HJu8Yzc", 10),
    "713f7162786d9b96c80191ce5724d6d5dd415dab8add6d666307289585d984a6": ("C0O7HJu8Yzc", 1190),
    "7fa4e7d884a69c7b2fa8ad2b836c8382d5f035ec838dc9a82667d2d43c3b6dd2": ("C0O7HJu8Yzc", 3700),
    "bc3b023ff7a39f5fc59eece1d90adb6bf7a4315bf19fcdaadb7e4f0c3071f95e": ("C0O7HJu8Yzc", 4200),
    # kat24 · Cure vs herO
    "560dd28bf95840187e3d9100087397573f8fc1921b0be520aecab55c7d11ca72": ("FW0yIIrw14A", 0),
    "a848148ee14d9bf8435e72ce1300be3e814d80d138eb72a6250b865c44346dee": ("FW0yIIrw14A", 980),
    "08b3696b0831df5d7b2caffe1b5811ea377d2139bd28eb0e0b5b88d2f70a9857": ("FW0yIIrw14A", 1730),
    "ad3ed58dafd8f861fc1e26b8653ea733ffcfef03e1d4ca1042b430022a34c3a4": ("FW0yIIrw14A", 2690),
    "567813db9b95eb1f6754e6e8647d4d9efcf9c942e5b7803c3394ed2b2e01218c": ("FW0yIIrw14A", 3140),
    # kat24 · ByuN vs GuMiho
    "b2b5d52ac8569d02abd8cf431743de431bed2a0d7a64dbd2b321f0bc742b5bf0": ("I0GMN80JT5M", 10),
    "e910edb0b341f63214ae4b95ea779a3755261cffaf3c6d2de600f3a39263df7d": ("I0GMN80JT5M", 1160),
    "472268807e4d6ebed023321e879fd80f584a62ef35f7f13f3eb90c1a58e4cdcc": ("I0GMN80JT5M", 2590),
    "573f6d4e1c1f6beb791063a146ecb781bbeceba6215007930be4f4c2fd84b268": ("I0GMN80JT5M", 3460),
    "ca15d8823c6f3e42178adea5ffefb672a3c92acf4f65fd0df2d7e3e6dd6c8bd0": ("I0GMN80JT5M", 4060),
    # kat24 · Cure vs HeroMarine
    "29ebf62cc8d570c9c54b80f708619d6159ac4a8f092b77dbb43722f06bb68934": ("fvf0Oz2wAeA", 0),
    "12dc4d1cc35794695f677f75047bdd2530fb1a829b5cdaef562a82debbf3d20f": ("fvf0Oz2wAeA", 690),
    "ec51031c5306afd9e8063d7f225c8159bd68ddce73bb8d46e1a5a9a496493156": ("fvf0Oz2wAeA", 1370),
    # kat24 · ByuN vs Maru
    "549181655fdc62a022253badf2c0ce9a1020db8373bb3722317927e332cbd564": ("lMGgrXnTazU", 0),
    "018428659dcfa586d0f247d32c3061cd8e2eadd77f6cda81233ed242b2f57529": ("lMGgrXnTazU", 1400),
    "b9c28e526a566830b07ebe127083fd0b271cedbf18f1010d41e0e099299aef56": ("lMGgrXnTazU", 2130),
    "4c29424bf1ac0c8729bd001214aa9be70ca8ad4d362f92318c56d676e7d02b4c": ("lMGgrXnTazU", 2750),
    "ce6c8c710534b51abc6347965931f8f6afa614c2e5f566f96c51f70d90f7bcd6": ("lMGgrXnTazU", 3680),
    # kat24 · Clem vs Serral
    "208c78952205fd9fbbfe83827b558849c640e9d2d4169f45d29815f26f3b00b9": ("oCUjoJ-h5cc", 10),
    "f3c855abb566f86c51e1835d33db12c9cdf2086708ac2c275a48dece872084df": ("oCUjoJ-h5cc", 1010),
    "341ee50d115c0acb9dbeb45bfad2eeebdaee4fd7d50a552beae5b8b71ae1c45a": ("oCUjoJ-h5cc", 1960),
    # kat24 · Clem vs Solar
    "b6b03508a897501eaf79261d4c0a2a6b3b50fde76876454e767423177a7feb32": ("uy_Me3Y_Rl0", 0),
    "15eab0e1efac07139b0002a40fa600b79c301e8e6151a39a8d160d50f2053269": ("uy_Me3Y_Rl0", 1670),
    "740e9ad5ecac860fe784519ecfddc3e80b2bba2ce8141fc444fc3db3977d1bff": ("uy_Me3Y_Rl0", 3020),
    "cb2eda048a794af60ae5075507dcfe7868b7014d1c8d50a9f5ceeca01e79d49a": ("uy_Me3Y_Rl0", 5200),
    "c6d8d9117d2c45ab69908462fb51d763de2af78b942799fd68de2d3b69b3dc1f": ("uy_Me3Y_Rl0", 6570),
    # spring24 · Maru vs Serral
    "de08c7d6de617e6f243b8eaad824938bb97eb2a33cf6ed00d5d686cc3ecfcdcb": ("1SXthxDUODM", 10),
    "bcf914a4e1fe83ea031cf7c9429e8edf91fae803ce038bd9f03974daee396a4f": ("1SXthxDUODM", 780),
    "b44463cda384700590cf3993c2ba0f3cdd6387662ef8fb2084907766b58d8bc2": ("1SXthxDUODM", 1530),
    "9c0b6a92defb78614fd441ee468529068b27f4b39e79b6617031e9a14422c782": ("1SXthxDUODM", 2180),
    # spring24 · Dark vs Maru
    "4fa7f0c6f172bef0db4679ebb5bea23bc6872a54af4528133f1b068279919c61": ("5U0KUNR6XLI", 0),
    "c7d610d8803f3a3de140c9e7bb88c8b4bd690dcb4e838d4edf5ededd962f7e89": ("5U0KUNR6XLI", 1100),
    "79dd787523c77cd31b78431e26d9a89c876c6db931d937a08e178691d096af6a": ("5U0KUNR6XLI", 1790),
    "5ef7660c0e3e56d7cd2545d54ed8f9166a3d54bd82f8993f0ae5dfc806cd8617": ("5U0KUNR6XLI", 3240),
    # spring24 · Clem vs herO
    "0982f50d87a58e5f31b35c0021975ca2e7220f3576919f34a2a67aba447c1963": ("KR651Hb5J-M", 10),
    "d7f03deb195f25a894fedd92621aeeeef4028d7724e4fa44f3f3927deda8f4d2": ("KR651Hb5J-M", 1090),
    "132de533f128ebc3f220890a3cc996bcf805d177b3d75c3b1fc97124d49f24c2": ("KR651Hb5J-M", 1440),
    # spring24 · Maru vs herO
    "7a63f869f10ae8b382fddba01aaa3364a4d4a26b6c4bdda5b5885d1535787b74": ("RS80Y-kGQDg", 0),
    "78a4cf3ea2325971472d92c4e186226a57bbdd4458b2342283f266d907819ab7": ("RS80Y-kGQDg", 870),
    "58759ce46e872a2235986b03832f7c071f90d7cf62de1d5d5b3f9338871ea793": ("RS80Y-kGQDg", 1420),
    "326a7db18895dac1d4315b55fc1b0a905024b0414b12ff1d0ae11f7454a148cc": ("RS80Y-kGQDg", 2340),
    "1bd9d3092cff4e3f9c168d9907d298fbe0e84f0bc073601b65f0c96cb093070c": ("RS80Y-kGQDg", 3040),
    # spring24 · ByuN vs Dark
    "12c84d8bbe003dd9fccff25f9cb2cd3ffd361736d6c39caebe003634c7a5ee78": ("_x1t2F0fy_U", 0),
    "0cb2fefa6997fcae323a0cb84095251918419e1979609b148d7f46884438a96d": ("_x1t2F0fy_U", 1110),
    "17d734f0ced7d98ffcbdf7c113fb40a96548872495edf3b59db2684b6326265f": ("_x1t2F0fy_U", 1510),
    "89653848678c0f67710198e2551f1b21baa295a4bf7460ad39354898356efa92": ("_x1t2F0fy_U", 3080),
    # spring24 · Oliveira vs Reynor
    "b0057154feef611cfedf9afe3725956446e18523b4db9b0024f5732c88ee8f93": ("rrypIVk4MzA", 10),
    "2f490ac005562504439ba3c3b631a7440225533c9727e5e6851abd50c7927525": ("rrypIVk4MzA", 1660),
    "de1980b5c7c7390d3e9cd0da04cbe267dd977f10f6e516e6d787656328ea2fd2": ("rrypIVk4MzA", 2930),
    "74ad61c4eb912b56131edc11477cdb86224188198de547c0d2708e558bc26dfc": ("rrypIVk4MzA", 3660),
    # spring24 · Oliveira vs Serral
    "d80557da24f7934998a9bb294336452c655ce1718e817d8af4d5197b76d2f7b1": ("wcTjIuobZVk", 10),
    "8eff31276c27961233833382347665513177bf1d6e06f041a193667feba53e5c": ("wcTjIuobZVk", 1270),
    "e17269e0c441f9f407591461bcaa1f05dbe6f8c71a823415159122786c13899e": ("wcTjIuobZVk", 2020),
    "da7d696fd61472f52b584b32a067ce586103679297b6dfa2e82b75d6bbe97423": ("wcTjIuobZVk", 3910),
    "4396ce72cf54e0dd15fbb2a850475599496acb50883f0887e4b6c4a43e39b233": ("wcTjIuobZVk", 4560),
}


# Additional casts of the same map. EWC Extra edits out breaks, so the two
# uploads need independently checked offsets even when the camera feed matches.
ALTERNATE_VIDEOS = {
    # The second official-feed segment starts with King Sejong Station (games 5–6).
    # Its 55:11 duration matches the remainder of the 1:55:52 broadcast from 1:00:41.
    "ae7e4d9b863e2e379b2777f6e804381c9d2114248c09dc2d993ed1671e3f3076": (
        ("Bilibili", "BV1ps411x7h7", 0, 2),
    ),
    # Maru vs Cure · Playoffs
    "7229037acd3afb167d3da9aa820ecb3860ac22c60e76f9ad252f0653fca5d38a": (
        ("YouTube", "8VfAcNgAXY4", 18915),
    ),
    "a296d97a7b4b4fc246784c94ff276339147c995e00d238aeae308156af1ce9b0": (
        ("YouTube", "8VfAcNgAXY4", 20295),
    ),
    "84ebb4a529cad8cddfe01375e624af0d35575ffecf4d47a08ad2290913e66fae": (
        ("YouTube", "8VfAcNgAXY4", 21065),
    ),
    "8ebdba097b6e1da0226bd4e4617c8def4c76c9e45cb12fd1795f8d9743d8cfa4": (
        ("YouTube", "8VfAcNgAXY4", 22285),
    ),
    # HeroMarine vs Lambo · Play-in
    "e644ba47cad7a802d63652308b8e156603951368f46544c370d9da86e2207ffc": (
        ("YouTube", "NX7vQimGvCU", 7535),
    ),
    "475dd6bbb105c7ecd6bf4d3f80ca2ef74504ab8851d5b87966cdb87adfb0b736": (
        ("YouTube", "NX7vQimGvCU", 8305),
    ),
    # HeroMarine vs Lambo · Decider
    "6e8a77dc4f368d30b8d8307c0ac8cb245797eb8ef759df137811894b9d568641": (
        ("YouTube", "NX7vQimGvCU", 16605),
    ),
    "a421c978cbc4c8f7c5e80b92413518fdeb4e989270b7b1fbe87b6f07e1950328": (
        ("YouTube", "NX7vQimGvCU", 17105),
    ),
    "7c6c7d4eb490a53738ccae22fd941d04fe029f546c0cbaf77873756566b3dea1": (
        ("YouTube", "NX7vQimGvCU", 17980),
    ),
}


# SC2Links match IDs, cross-checked against the tournament bracket, round and broadcast.
# Map offsets disambiguate rematches on a shared stream. No player-name matching at runtime.
_SERIES = (
    (39250, "c2IlcS7AHxM", (3640,)),  # WCS 2016 final
    # dallas25
    (63572, "DnxvB6kr5eQ", (2140, 3110, 3660, 4370, 4970)),
    (63575, "DnxvB6kr5eQ", (20290, 20890, 21990, 22990)),
    (63576, "DnxvB6kr5eQ", (25720, 26820, 28230, 28990, 29760)),
    (63570, "n56Len3aqWk", (27290, 28150, 28770, 31040)),
    # ewc24
    (62698, "-26SrDdYS9E", (2800, 4090, 4790)),
    (62700, "-26SrDdYS9E", (12330, 13820, 14360, 15800, 16290)),
    (62701, "-26SrDdYS9E", (18290, 19180, 19940)),
    (62702, "-26SrDdYS9E", (21320, 22000, 22850)),
    (62704, "-26SrDdYS9E", (29180, 30120, 30910, 31650, 32430)),
    (62706, "-26SrDdYS9E", (34540, 35740, 36390)),
    (62729, "0ADl8RYC7p4", (10, 450, 1620, 4080)),
    (62742, "3BHqO42GOd4", (0, 710)),
    (62711, "7bqf6MPeEF4", (0, 1420, 2060, 3150, 4420)),
    (62735, "84Wdu5Rk6fM", (30, 990, 1490)),
    (62716, "9UFAEfrmFP0", (0, 2060, 2930, 4380, 5220)),
    (62749, "CFtpc_y9hds", (0, 690, 1970, 2900, 4550)),
    (62748, "EyTC2VHneIA", (0, 950, 2470, 3880)),
    (62714, "JXTiBMYDzjY", (30, 470, 1020)),
    (62724, "OpRnZLgUPbk", (410, 1430, 2000, 3120)),
    (62721, "Q-Gqp1_PbIY", (30, 780, 1650)),
    (62737, "SSRWu_H7tCg", (10, 450, 980)),
    (62744, "VePTI8oz7_U", (10, 660, 1380)),
    (62740, "XRORVs1UZYw", (0, 930)),
    (62739, "a_CUYglDSTw", (10, 1970)),
    (62746, "bAkifkwXHp0", (10, 730, 1710, 2840)),
    (62699, "ho0jnaniSTc", (10, 1700, 2780, 3780, 4540)),
    (62725, "iiCQkborPQ4", (12660, 13960, 14920, 17370, 18270)),
    (62727, "iiCQkborPQ4", (24100, 25160, 26180, 27540, 28170)),
    (62708, "j8TVo2cwcKc", (3710, 5050, 5930)),
    (62720, "j8TVo2cwcKc", (29300, 29930, 30970, 31800, 32340)),
    (62712, "thtDj2x2igc", (2970, 3350, 3950, 4570)),
    (62713, "thtDj2x2igc", (6340, 8100, 8950, 9950, 11050)),
    (62715, "thtDj2x2igc", (15710, 16720, 17670, 18590, 20060)),
    (62717, "thtDj2x2igc", (21620, 22180, 22710, 23790)),
    (62736, "tk7AzKnTE98", (10, 660)),
    (62734, "v-hXQEcWVgc", (30, 570)),
    (62738, "xyqPMAL2o_E", (30, 890)),
    (62741, "y9pqL_TTCtc", (10, 1760)),
    # ewc25
    (63718, "HxKFRKELS00", (0, 460)),
    (63725, "IhZq9quQ0Lg", (3470, 4090, 5340, 6560)),
    (63727, "IyPcv7ELzxc", (30, 830, 1340)),
    (63712, "NX7vQimGvCU", (10010, 11110, 11410)),
    (63721, "NX7vQimGvCU", (31480, 32230)),
    (63740, "QYVLDo8Hva4", (50, 800, 2030)),
    (63731, "RSOY_xGWaHE", (10, 790, 1810, 3350)),
    (63738, "U7nOTpKQbrs", (40, 1430, 2180, 3440)),
    (63710, "cboc-092BKc", (30, 1230, 1720)),
    (63715, "g4WFDV6s8D8", (40, 620)),
    (63729, "k9tUYA6ekNY", (20, 990, 1590, 2320, 3280)),
    (63714, "oKd0cMAwYxg", (30, 490, 1400)),
    (63720, "oWilrBJNX3Y", (40, 740)),
    (63713, "u_d6K4LKw1Q", (60, 680, 1440)),
    (63743, "ui4To3hMV-U", (16790, 17560, 18450, 19200)),
    (63735, "vUhe3P6Y-XY", (40, 830, 1520)),
    (63730, "v_T4clveMX8", (40, 820, 2700, 3580, 5140)),
    (63741, "wRZ2Yz2zQhc", (30, 1070, 2500, 4290)),
    (63711, "wr2Eg4Srcoc", (30, 790)),
    # hangzhou26
    (63954, "SqQnk4vSzSo", (50, 810, 1520, 2460, 3340)),
    # hsc28
    (63933, "zKCom6YPouA", (7090, 8360, 8910, 10560, 11580)),
    (63934, "zKCom6YPouA", (13180, 13920, 14650)),
    (63935, "zKCom6YPouA", (16800, 17670, 18670)),
    (63936, "zKCom6YPouA", (20900, 21700, 22250, 23720, 25550)),
    (63937, "zKCom6YPouA", (27340, 27820, 28410, 28870)),
    (63938, "zKCom6YPouA", (30650, 31500, 32330, 32800)),
    (63939, "zKCom6YPouA", (39360, 40160, 41620, 42070)),
    # hsc29
    (64225, "694mhxfUR8Q", (6940, 7830)),
    (64228, "694mhxfUR8Q", (12930, 13880, 15070)),
    (64230, "694mhxfUR8Q", (21650, 22640, 23820, 25190, 26590)),
    (64232, "694mhxfUR8Q", (37340, 37890, 39770, 41140)),
    (64232, "Lo48yEbRcmk", (5920, 6330)),
    # kat24
    (62059, "1OwtRmfWEIE", (20, 1320, 2110)),
    (62060, "C0O7HJu8Yzc", (10, 1190, 3700, 4200)),
    (62052, "FW0yIIrw14A", (0, 980, 1730, 2690, 3140)),
    (62051, "I0GMN80JT5M", (10, 1160, 2590, 3460, 4060)),
    (62057, "fvf0Oz2wAeA", (0, 690, 1370)),
    (62056, "lMGgrXnTazU", (0, 1400, 2130, 2750, 3680)),
    (62053, "oCUjoJ-h5cc", (10, 1010, 1960)),
    (62049, "uy_Me3Y_Rl0", (0, 1670, 3020, 5200, 6570)),
    # spring24
    (62568, "1SXthxDUODM", (10, 780, 1530, 2180)),
    (62566, "5U0KUNR6XLI", (0, 1100, 1790, 3240)),
    (62557, "KR651Hb5J-M", (10, 1090, 1440)),
    (62561, "RS80Y-kGQDg", (0, 870, 1420, 2340, 3040)),
    (62562, "_x1t2F0fy_U", (0, 1110, 1510, 3080)),
    (62563, "rrypIVk4MzA", (10, 1660, 2930, 3660)),
    (62567, "wcTjIuobZVk", (10, 1270, 2020, 3910, 4560)),
)
_MATCH_BY_START = {(video, t): match for match, video, times in _SERIES for t in times}
SC2LINKS = {key: _MATCH_BY_START[pair] for key, pair in YOUTUBE.items() if pair in _MATCH_BY_START}
# These maps belong to verified series but have no verified start in the available broadcast.
SC2LINKS.update(
    {
        "f7da15c55f787a1ad66c487ee2921e389fc25e65387ebbc307dc2b6ca564d115": 63935,
        "469862db29a729eea86edc064bab929be92668ede8f0b52863da4cd7985f313e": 64225,
    }
)
