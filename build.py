"""Makes the shared TV guide: python build.py <output folder>. Writes guide.json and details.json there, or nothing at all (exit 1)."""
import base64, email.utils, gzip, http.client, json, os, re, sys, threading, time, unicodedata, urllib.error, urllib.parse, urllib.request, uuid, zlib
from xml.etree import ElementTree
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

env = os.environ.get
BOOT = env("GUIDE_PLUTO_BOOT", "https://boot.pluto.tv")
PLEX_USER = env("GUIDE_PLEX_USER", "https://plex.tv")
PLEX_PAGE = env("GUIDE_PLEX_PAGE", "https://watch.plex.tv/")
PLEX = env("GUIDE_PLEX", "https://epg.provider.plex.tv")
TUBI_LIST = env("GUIDE_TUBI_LIST", "https://raw.githubusercontent.com")
TUBI = env("GUIDE_TUBI", "https://tubitv.com")
XUMO = env("GUIDE_XUMO", "https://valencia-app-mds.xumo.com")
ROKU = env("GUIDE_ROKU", "https://app.roku.com")
LISTS = env("GUIDE_LISTS", "https://raw.githubusercontent.com")
LG = env("GUIDE_LG", "https://api.lgchannels.com")
OLD = env("GUIDE_OLD", "")

AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
AT_ONCE, PAUSE, TIMEOUT, TRIES = 6, 0.1, 25, 3
LONGEST_WAIT = 120   # a service that wants a longer wait is left alone until the next run
TIME_LIMIT = 720     # seconds for one service
# Local stations of the third service: its public list has them only on some days. number, name, logo
LOCAL = """
687450	25 News KXXV / KRHD	https://canvas-lb.tubitv.com/opts/nFlppDwdl5Z3Zg==/336146fe-7a27-4e45-ac1c-b4d57c74ca6c/CHgQeDoFMS4xLjlAAQ==
650251	Action News Jax	https://canvas-lb.tubitv.com/opts/0aGRcCxNNchxHw==/bd33bab9-1e4a-463f-82a9-c05828747be8/CHgQeDoFMS4xLjlAAQ==
650246	Boston 25 News (WFXT)	https://canvas-lb.tubitv.com/opts/zVb3CsyXl9allw==/2fd3a059-1ded-492f-aa65-96a8e6213f1b/CHgQeDoFMS4xLjlAAQ==
689473	CBS 6 Richmond WTVR	https://canvas-lb.tubitv.com/opts/7u12jTpbUtjcYA==/572073ab-5145-412f-b9d0-6711c73ab661/CHgQeDoFMS4xLjlAAQ==
603163	FOX 13 Salt Lake	https://canvas-lb.tubitv.com/opts/aoHcpw-jgBP1Dw==/fe0aa5de-826a-4acc-96e7-1d8e8f869718/CHgQeDoFMS4xLjlAAQ==
555118	FOX 2 Detroit	https://canvas-lb.tubitv.com/opts/6wedfRuxayjJQQ==/ce338343-c4ac-490a-b715-54f3b46c84ae/CHgQeDoFMS4xLjlAAQ==
555115	FOX 5 Atlanta	https://canvas-lb.tubitv.com/opts/im83lK4Bt61Nwg==/dc6af0ce-9711-4589-8d41-d4b2f8622c47/CHgQeDoFMS4xLjlAAQ==
555112	FOX LOCAL Austin	https://canvas-lb.tubitv.com/opts/RBbXDyt9gs3T7g==/17b79a3b-2fce-4809-b64b-1904a5cc2efc/CHgQeDoFMS4xLjlAAQ==
555116	FOX LOCAL Chicago	https://canvas-lb.tubitv.com/opts/T1G1wfKs9FXYow==/b2b6d3b0-fc88-4813-be71-347b0ba69474/CHgQeDoFMS4xLjlAAQ==
555108	FOX LOCAL Dallas | Fort Worth	https://canvas-lb.tubitv.com/opts/kXLZOMRfqEvaUA==/030bbbae-0d54-4b1b-9b97-716984f5a4e2/CHgQeDoFMS4xLjlAAQ==
555110	FOX LOCAL Houston	https://canvas-lb.tubitv.com/opts/9tfJR-k2rRki8A==/21cbc3da-b205-4f74-b573-1798806439fd/CHgQeDoFMS4xLjlAAQ==
555117	FOX LOCAL Milwaukee	https://canvas-lb.tubitv.com/opts/hG9CxJd1Sa66SQ==/22f99025-2584-4025-970d-1598a297b0a1/CHgQeDoFMS4xLjlAAQ==
555109	FOX LOCAL Minnesota	https://canvas-lb.tubitv.com/opts/QO30J2UsQZqE-Q==/f685141d-da87-4ad1-ae65-96d72c9f16a6/CHgQeDoFMS4xLjlAAQ==
555120	FOX LOCAL Orlando	https://canvas-lb.tubitv.com/opts/LF1nh9EEWtHPEA==/8b57f602-4cad-449f-8dfd-c94fdf5a7604/CHgQeDoFMS4xLjlAAQ==
555123	FOX LOCAL Philadelphia	https://canvas-lb.tubitv.com/opts/i6Ty5IPKg3iTHw==/893dd3ed-32cb-4ef7-8d7b-28371db19f20/CHgQeDoFMS4xLjlAAQ==
555111	FOX LOCAL Phoenix	https://canvas-lb.tubitv.com/opts/TWKr26m0q-5pKw==/f1c7b2b6-a6fc-4170-b184-98eb8d595748/CHgQeDoFMS4xLjlAAQ==
555114	FOX LOCAL San Francisco	https://canvas-lb.tubitv.com/opts/NBRBJIrLrI3V0w==/d2175866-3daf-45db-9e2c-043eac4de170/CHgQeDoFMS4xLjlAAQ==
555122	FOX LOCAL Tampa Bay	https://canvas-lb.tubitv.com/opts/R9Ekskqf6D5tdw==/9985a512-e07a-406f-8898-64752f1b5799/CHgQeDoFMS4xLjlAAQ==
721794	FOX13 Memphis	https://canvas-lb.tubitv.com/opts/QH762euSXPz1iA==/c84d610c-2935-45ac-8d83-843a64586faa/CHgQeDoFMS4xLjlAAQ==
721975	FOX23 Tulsa	https://canvas-lb.tubitv.com/opts/TFJ2nrVVCnY-_A==/725e3c88-34f1-4cb7-ad88-cbf6b56f6faa/CHgQeDoFMS4xLjlAAQ==
644787	KARE Minneapolis 11	https://canvas-lb.tubitv.com/opts/AWxb56ox5eXCvw==/2c79ec3a-39b0-41cd-82e3-18b1bacd9eba/CHgQeDoFMS4xLjlAAQ==
687455	KBZK News Bozeman	https://canvas-lb.tubitv.com/opts/ICxvJpjBxB91cg==/4cdba71e-4655-4162-8cbe-9b61fcb2b1cb/CHgQeDoFMS4xLjlAAQ==
603907	KCCI Very Iowa Des Moines 8	https://canvas-lb.tubitv.com/opts/riE9GYh_sl5TWg==/14d79fa8-04ea-4a04-9c57-22dca8e2851c/CHgQeDoFMS4xLjlAAQ==
603905	KCRA Very Sacramento 3	https://canvas-lb.tubitv.com/opts/vy9pKAa6UDfYcA==/48a1e3e7-1088-44c2-91e4-303d9285b9cb/CHgQeDoFMS4xLjlAAQ==
689435	KERO 23 Bakersfield	https://canvas-lb.tubitv.com/opts/0Y6Gij53XzyrDQ==/759fb168-5200-4814-b617-de844824b9a8/CHgQeDoFMS4xLjlAAQ==
586035	KETV Very Omaha 7	https://canvas-lb.tubitv.com/opts/isuXic7iLnf0Bg==/68e6bca8-e2d7-4615-8a29-531224c606ff/CHgQeDoFMS4xLjlAAQ==
603170	KGTV San Diego ABC10	https://canvas-lb.tubitv.com/opts/usfnfInlWAt3WA==/29a81952-02f7-4dd9-9aa9-8bb368d1b5c7/CHgQeDoFMS4xLjlAAQ==
689270	KGUN 9 Tucson News	https://canvas-lb.tubitv.com/opts/ynN2O3SllpuI0A==/d60ddc8d-83d2-4392-ab76-e8be5561fdc6/CHgQeDoFMS4xLjlAAQ==
603915	KHBS Very Arkansas 40	https://canvas-lb.tubitv.com/opts/6OaTlthwvW7Q8g==/b99826e1-4c75-41da-88e0-3fd39d7951fe/CHgQeDoFMS4xLjlAAQ==
610472	KHOU Houston 11	https://canvas-lb.tubitv.com/opts/1crcyOAFoOtisA==/452d6a80-53e0-4b00-aa07-ae0fccd17efa/CHgQeDoFMS4xLjlAAQ==
650208	KIRO Seattle	https://canvas-lb.tubitv.com/opts/2UtwKoNYwUwryA==/00215b33-768d-497e-9192-e0d43ddb8270/CHgQeDoFMS4xLjlAAQ==
687453	KIVI Idaho News 6 Boise	https://canvas-lb.tubitv.com/opts/SCVgKE1uKBUs9w==/305f86d1-4110-433a-b910-9a6bcab2bb84/CHgQeDoFMS4xLjlAAQ==
687449	KJRH 2 News Oklahoma	https://canvas-lb.tubitv.com/opts/sExlgyA12MWDaw==/83d5d5af-20d3-494b-8697-5f6a1801df40/CHgQeDoFMS4xLjlAAQ==
586032	KMBC Very Kansas City 9	https://canvas-lb.tubitv.com/opts/1hEXyTPHIfsTbg==/52f6c1a4-d6df-4ee8-8e4c-b6f409d6ca85/CHgQeDoFMS4xLjlAAQ==
603178	KMGH Denver 7+ News	https://canvas-lb.tubitv.com/opts/Wip8wYzIID6ipg==/bf147be9-a73f-4512-a28d-cf3429b8b83b/CHgQeDoFMS4xLjlAAQ==
687448	KMTV 3 News Omaha	https://canvas-lb.tubitv.com/opts/CNGMUuU8KsqP8g==/b4f8a8e0-d44c-480c-b6e6-2781bc0f2f69/CHgQeDoFMS4xLjlAAQ==
603169	KNXV Arizona ABC15	https://canvas-lb.tubitv.com/opts/OFD_TwGsQ0uRMg==/6b95d864-7476-45c3-a0b7-7865dfaf97e6/CHgQeDoFMS4xLjlAAQ==
687458	KOAA News 5 Colorado	https://canvas-lb.tubitv.com/opts/61l_hjycWEsCPQ==/e68a39c1-7715-4690-a4be-ef8182cde199/CHgQeDoFMS4xLjlAAQ==
603911	KOAT Very New Mexico 7	https://canvas-lb.tubitv.com/opts/_HFh9DlEqVUCNQ==/204e1438-d8f9-48ab-b48f-3395f0d00574/CHgQeDoFMS4xLjlAAQ==
588301	KOCO Very Oklahoma 5	https://canvas-lb.tubitv.com/opts/uvrics3i3tTWQA==/6ccfc749-ccf2-45d1-9d36-3dcdbda0560a/CHgQeDoFMS4xLjlAAQ==
685318	KPAX Missoula	https://canvas-lb.tubitv.com/opts/nqRdzuttp1w8WA==/4b3ea41f-c0a3-45c7-8ad9-9a8b49feb840/CHgQeDoFMS4xLjlAAQ==
646485	KPNX Phoenix 12 News	https://canvas-lb.tubitv.com/opts/AQmHlqD2DW_w9g==/b76eb6a0-df6b-4688-b5f8-de1a2a23430d/CHgQeDoFMS4xLjlAAQ==
688740	KRIS6 Corpus Christi	https://canvas-lb.tubitv.com/opts/jJR7JxhfTrDveg==/6f832c92-e8da-4e41-aae6-354a4c6fd750/CHgQeDoFMS4xLjlAAQ==
687460	KRTV Great Falls	https://canvas-lb.tubitv.com/opts/a2aRjhjsqT6cMQ==/7aa28d6a-6a4b-4ad3-aff7-4c1e4bfc895d/CHgQeDoFMS4xLjlAAQ==
603908	KSBW Very Monterey 8	https://canvas-lb.tubitv.com/opts/fcUfHfBMjp70Lw==/b8f6e518-aea1-4683-b4a1-6124785d87bf/CHgQeDoFMS4xLjlAAQ==
685307	KSBY News California	https://canvas-lb.tubitv.com/opts/5QPONnYGmxuokg==/ce41ca1f-0891-40c7-a0dc-f9d13e99e750/CHgQeDoFMS4xLjlAAQ==
618768	KSDK St. Louis 5	https://canvas-lb.tubitv.com/opts/topEvWSkPqV1tw==/ee01f2b8-c200-49dc-9e9d-78328c9a20ec/CHgQeDoFMS4xLjlAAQ==
603194	KSHB Kansas City 41	https://canvas-lb.tubitv.com/opts/dBgn4VGR1DW6-g==/331cd8ad-b836-4e3e-b268-834ba7fb6eae/CHgQeDoFMS4xLjlAAQ==
687452	KTNV 13 Action News	https://canvas-lb.tubitv.com/opts/b268dvjfVfArng==/16cb1af1-f10b-40c7-ae4a-55749d20c97c/CHgQeDoFMS4xLjlAAQ==
687470	KTVH News Helena	https://canvas-lb.tubitv.com/opts/uHIWn8ooscKFcg==/9dee2225-042d-4ecd-9641-7637b352fb6b/CHgQeDoFMS4xLjlAAQ==
618766	KUSA 9NEWS	https://canvas-lb.tubitv.com/opts/ke_ornWShTfyaw==/19de8aa2-e268-4204-96a3-5407fe3c6632/CHgQeDoFMS4xLjlAAQ==
644781	KXTV Sacramento ABC10	https://canvas-lb.tubitv.com/opts/3L7TJr0xXaHO9w==/991de5a1-427b-4ed5-a594-8951c59897fc/CHgQeDoFMS4xLjlAAQ==
685308	NBC 26 WGBA Green Bay	https://canvas-lb.tubitv.com/opts/YNOACPZJKAYLWg==/cba3a3d4-d2ab-4bdd-bd7b-578af1094204/CHgQeDoFMS4xLjlAAQ==
687474	News 3 WTKR Norfolk	https://canvas-lb.tubitv.com/opts/iQl7I0aYIMtHQQ==/e425cc6c-e95f-4983-b2a7-fa583f925f78/CHgQeDoFMS4xLjlAAQ==
687468	Q2 News Billings	https://canvas-lb.tubitv.com/opts/xhyI2tX2k51zYA==/3a067014-7789-48eb-a234-da3ee43aae12/CHgQeDoFMS4xLjlAAQ==
603181	Tampa Bay 28	https://canvas-lb.tubitv.com/opts/gCeHPYsh05ZffA==/a16b88e6-a9cd-4dc6-a575-299ae098ef01/CHgQeDoFMS4xLjlAAQ==
687451	TMJ4 News Milwaukee	https://canvas-lb.tubitv.com/opts/beBGSyz_JPEt1g==/b4316034-83c2-4f21-86b5-255caf1f8742/CHgQeDoFMS4xLjlAAQ==
610463	Very Boston WCVB	https://canvas-lb.tubitv.com/opts/hdPtjnljSskY1Q==/8da5a668-c2a6-4e29-aebd-e1e0e02e06b6/CHgQeDoFMS4xLjlAAQ==
610468	WAPT Very Jackson 16	https://canvas-lb.tubitv.com/opts/537mhWuTjR1cZQ==/472cb308-736a-40c2-9d33-6d6710db802d/CHgQeDoFMS4xLjlAAQ==
603906	WBAL Very Baltimore 11	https://canvas-lb.tubitv.com/opts/-siY3OmlqWT_qw==/774c9b9e-6011-422f-b77b-8715b998c56d/CHgQeDoFMS4xLjlAAQ==
618764	WBNS Columbus 10	https://canvas-lb.tubitv.com/opts/C-3Otin44uc07g==/6ec69244-f610-4695-bfa5-42cb8f1b7410/CHgQeDoFMS4xLjlAAQ==
685306	WCPO 9 Cincinnati	https://canvas-lb.tubitv.com/opts/HaYxziXixQ0sBg==/8ccb05f8-edf8-48e0-863a-6ced165d53b8/CHgQeDoFMS4xLjlAAQ==
586034	WDSU Very New Orleans 6	https://canvas-lb.tubitv.com/opts/cuSwZBMHxBV7Ig==/436e9ae0-a00d-4d29-a387-5929d5561cad/CHgQeDoFMS4xLjlAAQ==
603904	WESH Very Orlando 2	https://canvas-lb.tubitv.com/opts/UlfBN5Zw_XwBsA==/9472475f-b199-47e0-b493-c8e157d17817/CHgQeDoFMS4xLjlAAQ==
578084	WEWS Cleveland News 5	https://canvas-lb.tubitv.com/opts/akCVHuSLZLd3zQ==/21de67c5-13a9-4d90-ac8a-5bdd60c4b402/CHgQeDoFMS4xLjlAAQ==
610470	WFAA Dallas–Fort Worth 8	https://canvas-lb.tubitv.com/opts/2HnLVRH9sngiLQ==/bdc8b906-9dde-4c4a-a587-4014d3e4df38/CHgQeDoFMS4xLjlAAQ==
618765	WFMY Greensboro 2	https://canvas-lb.tubitv.com/opts/X5Rc0LSutUJ6GA==/dec6f7c5-0a9a-4299-8fb7-9a634a4598f5/CHgQeDoFMS4xLjlAAQ==
650241	WFTV Orlando	https://canvas-lb.tubitv.com/opts/W2rx-3aEPpG_MQ==/f0d572b2-5323-4bd1-a3d8-dcd3e85f974f/CHgQeDoFMS4xLjlAAQ==
603917	WGAL Very Lancaster 8	https://canvas-lb.tubitv.com/opts/vFRSpdoQ4vZkWA==/04771d5a-5adf-4e6d-bbdc-d0815e36b5a3/CHgQeDoFMS4xLjlAAQ==
628896	WHIO Dayton	https://canvas-lb.tubitv.com/opts/MIgqNw5y6U-Tww==/b6a780d1-6d6d-47b3-aa3b-8a8ee742ac46/CHgQeDoFMS4xLjlAAQ==
603909	WISN Very Milwaukee 12	https://canvas-lb.tubitv.com/opts/G6kaQNdQEQR6Gw==/d25a4008-678e-48a0-be6d-570486eff01f/CHgQeDoFMS4xLjlAAQ==
610467	WJCL Very Savannah 22	https://canvas-lb.tubitv.com/opts/m-fuWV9mRILBmQ==/b2ec08ed-9e78-445f-8b49-9323f196a175/CHgQeDoFMS4xLjlAAQ==
689437	WKBW 7 News Buffalo	https://canvas-lb.tubitv.com/opts/b9L5MttpZO-n5w==/106139f5-cc7a-43ec-9352-3b2f83a96711/CHgQeDoFMS4xLjlAAQ==
644788	WKYC Cleveland 3	https://canvas-lb.tubitv.com/opts/NXg6No5daaMlGA==/03595949-be0e-4c87-9507-c20a8fde242d/CHgQeDoFMS4xLjlAAQ==
687459	WLEX LEX18 News Lexington	https://canvas-lb.tubitv.com/opts/dJ8QAPIffc33Sg==/29fc41c5-9b40-4794-9269-e8f60e147832/CHgQeDoFMS4xLjlAAQ==
603910	WLKY Very Louisville 32	https://canvas-lb.tubitv.com/opts/Ekufi9F1ZosDEw==/a9026a7e-53a2-4a08-89d6-223df62e9d32/CHgQeDoFMS4xLjlAAQ==
591002	WLWT Very Cincinnati 5	https://canvas-lb.tubitv.com/opts/Zx_fQ8mC2tUfUQ==/15d7ad7d-a1ed-45bd-aa49-fef2d30bac20/CHgQeDoFMS4xLjlAAQ==
692074	WMAR 2 Baltimore	https://canvas-lb.tubitv.com/opts/xXOCG4vzUl16Pg==/1ca1f944-34e3-4735-bf58-27af61762549/CHgQeDoFMS4xLjlAAQ==
603918	WMOR Very Tampa Bay 32	https://canvas-lb.tubitv.com/opts/A86zp-VaAK5BBw==/677269c0-5f19-4be5-ab87-7ab451565d5e/CHgQeDoFMS4xLjlAAQ==
610466	WMTW Very Maine 8	https://canvas-lb.tubitv.com/opts/jyRBgTtq5TBU_A==/c26080ca-ad78-4448-8d95-355ae515aa13/CHgQeDoFMS4xLjlAAQ==
578082	WMUR Very New Hampshire 9	https://canvas-lb.tubitv.com/opts/y_E66XeOMH3a8Q==/08428b49-8dd0-446e-9b7b-c7aa1c824400/CHgQeDoFMS4xLjlAAQ==
610464	WPBF Very South Florida 25	https://canvas-lb.tubitv.com/opts/BaCHp6IEVLGxUA==/e82506d8-4371-46d2-85bf-447e70bf9ae2/CHgQeDoFMS4xLjlAAQ==
603171	WPTV West Palm Beach 5	https://canvas-lb.tubitv.com/opts/kBokOrACL8Ms9w==/78911815-9a05-4a80-ac8e-2b5df4fee511/CHgQeDoFMS4xLjlAAQ==
610469	WPTZ Very Champlain 5	https://canvas-lb.tubitv.com/opts/E9IV0NUegkfnvw==/16077c71-00d2-4dee-95a6-4855f945208c/CHgQeDoFMS4xLjlAAQ==
628892	WPXI Pittsburgh	https://canvas-lb.tubitv.com/opts/z76YU73JDTgafA==/b3787fba-1008-451b-bace-0aeaeeef8399/CHgQeDoFMS4xLjlAAQ==
618769	WSB Atlanta	https://canvas-lb.tubitv.com/opts/YAfPU12DnQ_fGA==/ea1dac01-4dff-4d55-b64f-934e40c15467/CHgQeDoFMS4xLjlAAQ==
650252	WSOC Charlotte	https://canvas-lb.tubitv.com/opts/qNO4KNBFwJh4rg==/9c9c952e-6a73-4104-bf70-6026cb323ab3/CHgQeDoFMS4xLjlAAQ==
578083	WTAE Very Pittsburgh 4	https://canvas-lb.tubitv.com/opts/wn0hd3tUBINiNA==/38a66630-e38f-40ff-8007-8a09b6b0aff8/CHgQeDoFMS4xLjlAAQ==
623575	WTHR Indianapolis 13	https://canvas-lb.tubitv.com/opts/zJ2CsjZSWOREgA==/a1ece8dd-09cc-4af0-956f-dc924a8bd186/CHgQeDoFMS4xLjlAAQ==
644789	WTIC Hartford FOX61	https://canvas-lb.tubitv.com/opts/hVC-PLH2kLhoaA==/2dcf249c-df07-4ffa-9f7c-3bd6e6fca368/CHgQeDoFMS4xLjlAAQ==
603175	WTVF Nashville 5	https://canvas-lb.tubitv.com/opts/uvvb7m7c56DaAA==/28292617-fb72-4ad0-bc03-8a31da5c2143/CHgQeDoFMS4xLjlAAQ==
687454	WTXL Tallahassee	https://canvas-lb.tubitv.com/opts/Fes6mqDt3RlvAw==/358061d0-f749-48e4-9beb-d919ffc57fac/CHgQeDoFMS4xLjlAAQ==
610471	WUSA DC/MD/VA 9	https://canvas-lb.tubitv.com/opts/vKDPYT9kMVQoOg==/16ed6354-f9fc-4b18-9f64-8c7ce0b786f8/CHgQeDoFMS4xLjlAAQ==
586036	WVTM Very Alabama 13	https://canvas-lb.tubitv.com/opts/59HIDjmpAdX4WA==/d8582821-b6fa-4698-b188-f9745bc3d9c5/CHgQeDoFMS4xLjlAAQ==
618767	WXIA 11Alive	https://canvas-lb.tubitv.com/opts/QxQo9CyJhy48WQ==/a80d1375-0d83-4375-b6ac-a25ea1e51708/CHgQeDoFMS4xLjlAAQ==
610465	WXII Very Carolina 12	https://canvas-lb.tubitv.com/opts/SyEQhYwg_M3CPw==/533b0e82-7e1f-4213-8447-867d8a4ce393/CHgQeDoFMS4xLjlAAQ==
677785	WXMI FOX 17 West Michigan	https://canvas-lb.tubitv.com/opts/CE2AwcjIeOv_Ug==/9c9a4875-7b0a-4775-bddb-74db27263e61/CHgQeDoFMS4xLjlAAQ==
578085	WXYZ Detroit 7 Action News	https://canvas-lb.tubitv.com/opts/yG0WnzS_3bm65Q==/9b136cff-e70a-4a55-9cc4-30b318851cef/CHgQeDoFMS4xLjlAAQ==
603914	WYFF Very S. Carolina 4	https://canvas-lb.tubitv.com/opts/B9WVuUOC1-Ae-Q==/ae1962c4-e4ca-4d39-a640-0ce16a095932/CHgQeDoFMS4xLjlAAQ==
""" if not env("GUIDE_XUMO_ALL") else ""
# The channels of the fourth service that the remote shows (TV_M in its index.html). GUIDE_XUMO_ALL is for the test
WANTED = set("""9995100 9995102 9995103 99951162 99951163 99951164 99951165 99951166 99951167 99951168 99951180 99951181 99951182 99951183 99951185 99951226 99951227 99951228 99951229 99951238 99951244 99951247 99951255 99951256 99951257 99951259 99951318 99951323 99951459 99951464 99951525 99951547 99951556 99951592 99951610 99991621 99991708""".split()) if not env("GUIDE_XUMO_ALL") else None
NOW = int(time.time())
FROM, TO = NOW // 60 - 60, NOW // 60 + 14 * 60   # minutes
BAD_SHAPE = (AttributeError, KeyError, TypeError, ValueError, IndexError)


NOTES = []   # goes into guide.json too, so that anybody can see how the last run went


class Fail(Exception):
    def __init__(self, text, code=0):
        super().__init__(text)
        self.code = code


def retry_after(headers):
    v = (headers.get("Retry-After") or "").strip()
    if v.isdigit():
        return int(v)
    try:
        return max(1, email.utils.parsedate_to_datetime(v).timestamp() - time.time())
    except (TypeError, ValueError):
        return 0


class Service:
    """One service: its requests, its session, and the channels whose times are missing from this run."""

    def __init__(self, key, name):
        self.key, self.name = key, name
        self.lock, self.pass_lock = threading.Lock(), threading.Lock()
        self.requests = self.bad = self.passes = 0
        self.until, self.end, self.stop = 0, time.time() + TIME_LIMIT, ""
        self.session = None
        self.rows, self.texts, self.missing = {}, {}, set()

    def say(self, text):
        print(f"{self.name}: {text}", flush=True)
        NOTES.append(f"{self.name}: {text}")

    def get(self, url, headers=None, data=None, plain=False):
        error = ""
        for n in range(TRIES):
            while not self.stop and time.time() < self.until:   # a 429 holds back all requests to this service
                time.sleep(min(1, max(0.01, self.until - time.time())))
            if not self.stop and time.time() > self.end:
                self.stop = "out of time"
            if self.stop:
                raise Fail(self.stop)
            with self.lock:
                self.requests += 1
            pause = 2 + 4 * n
            try:
                q = urllib.request.Request(url, data, {"User-Agent": AGENT, "Accept": "*/*", "Accept-Encoding": "gzip", **(headers or {})})
                with urllib.request.urlopen(q, timeout=TIMEOUT) as r:
                    body = r.read()
                    if r.headers.get("Content-Encoding") == "gzip" or body[:2] == b"\x1f\x8b":
                        body = gzip.decompress(body)
                text = body.decode("utf-8", "replace") if plain else json.loads(body)
                self.bad = 0
                time.sleep(PAUSE)
                return text
            except urllib.error.HTTPError as e:
                e.close()
                error, wait = f"answer {e.code}", retry_after(e.headers)
                if e.code == 429 or e.code == 503 and wait:
                    wait = wait or 30 * (n + 1)
                    if wait > LONGEST_WAIT:
                        self.stop = f"busy, asks to wait {wait:.0f} s"
                        raise Fail(self.stop, e.code)
                    self.until, pause = max(self.until, time.time() + wait), 0
                elif e.code < 500 and e.code != 408:
                    if e.code in (401, 403):
                        self.failed(error)
                    raise Fail(error, e.code)
            except (OSError, http.client.HTTPException, ValueError, EOFError, zlib.error) as e:
                error = f"{type(e).__name__}: {e}"[:120]
            if n < TRIES - 1:
                time.sleep(pause)
        self.failed(error)
        raise Fail(error)

    def failed(self, error):
        self.bad += 1
        if self.bad >= 10:
            self.stop = "gave up after 10 failures in a row, last: " + error

    def ask(self, path):
        """A request with the anonymous session of the first or the second service. A refused session is renewed, twice at most."""
        for again in (False, True):
            with self.pass_lock:
                if not self.session:
                    self.passes += 1
                    self.session = self.new_session()
                mine = self.session
            try:
                return self.get(mine[0] + path, mine[1])
            except Fail as e:
                if e.code not in (401, 403) or again:
                    raise
                with self.pass_lock:
                    if self.session is mine:
                        if self.passes > 2:
                            raise
                        self.session = None

    def each(self, jobs, work):
        """All jobs, a few at a time. Gives back the ones that failed."""
        def one(job):
            try:
                work(job)
            except Fail as e:
                return job, str(e)
            except BAD_SHAPE as e:
                return job, f"unexpected answer ({type(e).__name__})"
        with ThreadPoolExecutor(AT_ONCE) as pool:
            out = [r for r in pool.map(one, jobs) if r]
        if out:
            self.say(f"{len(out)} of {len(jobs)} calls failed ({out[0][1]})")
        return [job for job, _ in out]

    def add(self, key, start, stop, title, episode, text):
        """One show; times in seconds."""
        a, b = int(start // 60), int(stop // 60)
        if b <= a or b <= FROM or a >= TO:
            return
        key = self.key + ":" + key
        with self.lock:
            had = self.rows.setdefault(key, {})
            if a not in had:
                had[a] = [a, b - a, title or "", episode or ""]
                text = (text or "").strip()[:260]
                if text:
                    self.texts.setdefault(key, {})[a] = text


def seconds(s):
    return datetime.fromisoformat(re.sub(r"(Z|\+0000)$", "+00:00", s)).timestamp()


def cut(s):
    return (s or "").strip()[:300]


def some(l, what="channels"):
    if not l:
        raise Fail("no " + what + " in the answer")
    return l


def parts(l, n):
    return [l[i:i + n] for i in range(0, len(l), n)]


# ---- The four services. Each gives its parts of guide.json and fills rows, texts and missing. ----

def pluto(s, old):
    def new_session():
        j = s.get(BOOT + "/v4/start?appName=web&appVersion=8.0.0&deviceVersion=120&deviceModel=web&deviceMake=chrome&deviceType=web"
                  "&clientModelNumber=1.0.0&serverSideAds=false&clientID=" + str(uuid.uuid4()))
        return j["servers"]["channels"], {"Authorization": "Bearer " + j["sessionToken"]}
    s.new_session = new_session
    out = {"p": {"data": []}, "pc": old.get("pc") or {"data": []}}
    for c in s.ask("/v2/guide/channels?channelIds=&offset=0&limit=1000&sort=number%3Aasc")["data"]:
        if c.get("stitched") and c.get("id"):
            logo = [{"type": i["type"], "url": i.get("url") or ""} for i in c.get("images") or [] if i.get("type") == "colorLogoPNG"][:1]
            out["p"]["data"].append({"id": c["id"], "name": c.get("name") or "", "number": c.get("number") or 0, "stitched": {}, "summary": cut(c.get("summary")), "images": logo})
    ids = [c["id"] for c in some(out["p"]["data"])]
    try:
        out["pc"] = {"data": some([{"name": c["name"], "channelIDs": c.get("channelIDs") or []} for c in s.ask("/v2/guide/categories?limit=1000")["data"]], "categories")}
    except (Fail, *BAD_SHAPE) as e:
        s.say(f"no categories ({e}), the old ones stay")

    def work(job):
        start, length, l = job
        when = datetime.fromtimestamp(start * 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:00.000Z")
        for c in s.ask(f"/v2/guide/timelines?start={urllib.parse.quote(when)}&duration={length}&channelIds={','.join(l)}")["data"]:
            for t in c.get("timelines") or []:
                e = t.get("episode") or {}
                s.add(c["channelId"], seconds(t["start"]), seconds(t["stop"]), t.get("title") or e.get("name"), e.get("name"), e.get("description"))
    first, last = FROM // 30 * 30, -(-TO // 30) * 30
    for _, _, l in s.each([(a, min(360, last - a), l) for a in range(first, last, 360) for l in parts(ids, 80)], work):
        s.missing.update("p:" + i for i in l)
    return out


def plex(s, old):
    def new_session():
        me = str(uuid.uuid4())
        ask = {"Accept": "application/json", "Content-Type": "application/json", "X-Plex-Client-Identifier": me, "X-Plex-Product": "Plex Mediaverse", "X-Plex-Provider-Version": "7.2"}
        try:
            j = s.get(PLEX_USER + "/api/v2/users/anonymous", ask, b"")
        except Fail as e:
            if e.code not in (400, 403, 404, 422) or s.stop:
                raise
            s.say(f"the plain question for a guest pass: {e}. Again, by way of their page")
            try:
                with urllib.request.urlopen(urllib.request.Request(PLEX_PAGE, headers={"User-Agent": AGENT}), timeout=TIMEOUT) as page:
                    cookies = "; ".join(c.split(";")[0] for c in page.headers.get_all("Set-Cookie") or [])
            except (OSError, http.client.HTTPException) as x:
                raise Fail(f"their page: {x}"[:120])
            j = s.get(PLEX_USER + "/api/v2/users/anonymous", {**ask, "Origin": "https://watch.plex.tv", "Referer": "https://watch.plex.tv/", **({"Cookie": cookies} if cookies else {})}, b"")
        return PLEX, {"Accept": "application/json", "X-Plex-Token": j["authToken"], "X-Plex-Client-Identifier": me, "X-Plex-Product": "Plex Mediaverse", "X-Plex-Provider-Version": "7.2"}
    s.new_session = new_session
    channels = []
    for c in s.ask("/lineups/plex/channels")["MediaContainer"]["Channel"]:
        media = c.get("Media") or []
        if c.get("gridKey") and not any(m.get("drm") for m in media):
            keys = [p["key"].split("?")[0] for m in media[:1] for p in (m.get("Part") or [])[:1] if p.get("key")]
            channels.append({"id": c.get("id") or "", "gridKey": c["gridKey"], "title": c.get("title") or "", "callSign": c.get("callSign") or "", "thumb": c.get("thumb") or "",
                             "summary": cut(c.get("summary")), "Media": [{"Part": [{"key": k}]} for k in keys]})
    grids = [c["gridKey"] for c in some(channels)]
    mine, found, before = set(grids), {}, dict(old.get("xc") or [])
    try:
        genres = [(g["identifier"], g["title"]) for f in s.ask("/")["MediaProvider"]["Feature"] for g in f.get("GridChannelFilter") or [] if g.get("identifier") and g.get("title")]

        def genre(g):
            l = s.ask("/lineups/plex/channels?genre=" + urllib.parse.quote(g[0], safe=""))["MediaContainer"].get("Channel") or []
            found[g[1]] = [c["gridKey"][-8:] for c in l if c.get("gridKey") in mine]
        s.each(some(genres, "genres"), genre)
        xc = [[t, found.get(t) or before.get(t)] for t in dict.fromkeys(t for _, t in genres) if found.get(t) or t not in found and before.get(t)]
    except (Fail, *BAD_SHAPE) as e:
        s.say(f"no genres ({e}), the old ones stay")
        xc = list(before.items())

    def grid(job):
        for v in (lambda m: m.get("Metadata") or m.get("Video") or [])(s.ask(f"/grid?channelGridKey={job[0]}&date={job[1]}")["MediaContainer"]):
            up = v.get("grandparentTitle")
            for m in v.get("Media") or []:
                if m.get("beginsAt") and m.get("endsAt"):
                    s.add(job[0], int(m["beginsAt"]), int(m["endsAt"]), up or v.get("title"), v.get("title") if up else "", v.get("summary"))
    days = sorted({datetime.fromtimestamp(t * 60, timezone.utc).strftime("%Y-%m-%d") for t in (FROM, TO - 1)})
    s.missing.update("x:" + g for g, _ in s.each([(g, d) for d in days for g in grids], grid))
    return {"x": {"MediaContainer": {"Channel": channels}}, "xc": xc}


def tubi(s, old):
    before = {c["id"]: c for c in (old.get("t") or {}).get("data") or []}
    try:
        text = s.get(TUBI_LIST + "/BuddyChewChew/app-m3u-generator/main/playlists/tubi_all.m3u", plain=True)
    except Fail as e:                     # somebody else's list, gone since the end of 2026: then the channels that we know already
        s.say(f"no list of channels ({e}), asking for those of the last run")
        text = ""
    all_ = {}
    for i, logo, name in re.findall(r'^#EXTINF:.*?tvg-id="([0-9]+)"(?:.*?tvg-logo="([^"]*)")?.*?",(.+)$', text, re.M):
        all_.setdefault(i, {"id": i, "name": name.strip(), "logo": logo, "on": False, "about": ""})
    for i, c in before.items():           # also those that fell out of that list: what Tubi doesn't play anymore is off
        all_.setdefault(i, {**c, "on": False})
    some(all_)
    for i, name, logo in (l.split("\t") for l in LOCAL.strip().splitlines()):
        all_.setdefault(i, {"id": i, "name": name, "logo": logo, "on": False, "about": ""})

    def work(l):
        for c in s.get(TUBI + "/oz/epg/programming?content_id=" + ",".join(l))["rows"]:
            i = str(c["content_id"])
            if i not in all_:
                continue
            all_[i]["on"] = any(re.fullmatch(r"hlsv\d+", v.get("type") or "") and (v.get("manifest") or {}).get("url") for v in c.get("video_resources") or [])
            all_[i]["about"] = cut(c.get("description"))
            for p in c.get("programs") or []:
                s.add(i, seconds(p["start_time"]), seconds(p["end_time"]), p.get("title"), p.get("episode_title"), p.get("description"))
    for l in s.each(parts(list(all_), 20), work):
        for i in l:
            s.missing.add("t:" + i)
            if i in before:
                all_[i].update(on=before[i]["on"], about=before[i]["about"])
    if not any(c["on"] for c in all_.values()):
        raise Fail("not one channel is on")
    return {"t": {"data": list(all_.values())}}


def xumo(s, old):
    def work(six):
        day = datetime.fromtimestamp(six * 21600, timezone.utc).strftime("%Y%m%d")
        problem = None
        for page in range(40):
            try:
                j = s.get(f"{XUMO}/v2/epg/10006/{day}/{six % 4}.json?f=asset.title&f=asset.descriptions&limit=50&offset={page * 50}", {"Origin": "https://play.xumo.com", "Referer": "https://play.xumo.com/"})
                if not j.get("channels"):
                    break
                for c in j["channels"]:
                    if WANTED and str(c["channelId"]) not in WANTED:
                        continue
                    for p in c.get("schedule") or []:
                        a = (j.get("assets") or {}).get(p.get("assetId")) or {}
                        d = a.get("descriptions") or {}
                        s.add(str(c["channelId"]), seconds(p["start"]), seconds(p["end"]), a.get("title"), a.get("episodeTitle"), d.get("small") or d.get("tiny") or d.get("medium"))
            except Fail as e:
                if e.code == 400 and page:
                    break                 # after the last page
                problem = e
                if s.stop or e.code:
                    break
            except BAD_SHAPE as e:
                problem = Fail(f"unexpected answer ({type(e).__name__})")
        if problem:
            raise problem
    if s.each(range(FROM // 360, (TO - 1) // 360 + 1), work):
        s.missing.add("m:")               # which channels were on a lost page isn't known
    return {}


def name_key(s):
    """The same channel at another service: how it is written doesn't matter."""
    s = "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if not unicodedata.combining(c)).replace("&", " and ")
    s = re.sub(r"\b24\s*[/x]\s*7\b|\s+(?:presented )?by\s.*$|\(.*?\)", " ", re.sub(r"['’.!]", "", s))
    return re.sub(r"[^a-z0-9+]+", "", re.sub(r"\b(?:the|tv|channel|network|and|usa|show|plus|live|free)\b", " ", s))


def roku(s, old):
    """The channels that are free, not copy-protected, and that no other service here has."""
    today = NOW // 86400
    have = {name_key(c.get("name")) for k in "pt" for c in (old.get(k) or {}).get("data") or [] if k == "p" or c.get("on")}
    have |= {name_key(c.get("title")) for c in ((old.get("x") or {}).get("MediaContainer") or {}).get("Channel") or []}
    known, no = {c["id"]: c for c in (old.get("r") or {}).get("data") or []}, dict(old.get("rx") or {})
    part = lambda i: ROKU + "/api/v2/homescreen/content/" + urllib.parse.quote("https://content.sr.roku.com/content/v1/roku-trc/" + i, safe="")
    stations = {}
    for c in s.get(ROKU + "/api/v2/epg").get("collections") or []:
        t = (c.get("features") or {}).get("station") or {}
        i = (t.get("meta") or {}).get("id") or ""
        if t.get("providerId") == "rokuavod" and re.fullmatch(r"[0-9a-f]{32}", i) and t.get("title"):
            stations.setdefault(i, t)
    some(stations)
    ask, out = [], {}
    for i, t in stations.items():
        if not have or name_key(t["title"]) in have:
            continue
        if i in known and today - known[i].get("day", 0) < 7 and known[i].get("name") == t["title"].strip():   # another name: another channel, so it is looked at again
            out[i] = known[i]
        elif i in known or today - no.get(i, 0) >= 7:
            ask.append(i)

    def look(i):
        d, t = s.get(part(i)), stations[i]
        v = (d.get("viewOptions") or [{}])[0]
        videos = (v.get("media") or {}).get("videos") or []
        if v.get("license") != "Free" or not videos or any(q.get("drmAuthentication") or q.get("videoType") != "HLS" for q in videos):
            no[i] = today
            return
        kinds = [g.lower() for g in d.get("genres") or []] + [c.split("-v2-")[-1].replace("cat-epg-neighborhood-", "").replace("-", " ") for c in d.get("categories") or [] if c.startswith("cat-epg-neighborhood")]
        art = ((t.get("imageMap") or {}).get("gridEpg") or {}).get("path") or ""
        out[i] = {"id": i, "name": t["title"].strip(), "num": int(t["displayNumber"]) if str(t.get("displayNumber") or "").isdigit() else 0, "logo": art, "about": cut(d.get("description")), "kinds": list(dict.fromkeys(kinds))[:12], "day": today}
    for i in s.each(ask, look):
        if i in known:
            out[i] = known[i]
    taken, data = set(), []
    for c in sorted(out.values(), key=lambda c: (c["num"], c["name"])):   # some are there twice
        k = name_key(c["name"])
        if k not in taken:
            taken.add(k)
            data.append(c)
    when = datetime.fromtimestamp(FROM * 60, timezone.utc)
    before, titles, wanted, series = old.get("shows") or {}, {}, {}, {}

    def schedule(i):
        rows = []
        for v in s.get(f"{ROKU}/api/v2/epg/schedule?ref=epg&tpl_date={when:%Y-%m-%d}&tpl_hour={when:%H}&tpl_stationId={i}").get("view") or []:
            o = (v.get("features") or {}).get("otaOptions") or {}
            if o.get("start") and o.get("end") and o["end"] // 60 > FROM and o["start"] // 60 < TO:
                rows.append((o["start"], o["end"], o.get("rokuId") or ""))
        wanted[i] = rows
    for i in s.each([c["id"] for c in data], schedule):
        s.missing.add("r:" + i)
    had = {(k[2:], r[0]): r for k, l in before.items() if k.startswith("r:") for r in l}

    def title(p):
        d = s.get(part(p))
        up, sid = "", ((d.get("series") or {}).get("meta") or {}).get("id")
        if sid:
            if sid not in series:
                series[sid] = s.get(part(sid)).get("title") or ""
            up = series[sid]
        titles[p] = (up or d.get("title") or "", (d.get("title") or "") if up and up != d.get("title") else "", d.get("description") or "")
    s.each(sorted({p for i, l in wanted.items() for a, _, p in l if p and (i, a // 60) not in had}), title)
    names = {c["id"]: c["name"] for c in data}
    for i, l in wanted.items():
        for a, b, p in l:
            r = had.get((i, a // 60))
            t = titles.get(p) or ((r[2], r[3], "") if r else (names[i], "", ""))
            s.add(i, a, b, *t)
    # does a visitor without an account get a stream? The TV app asks the same way
    if data:
        try:
            jar = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
            def go(path, body=None, head={}):
                with jar.open(urllib.request.Request(ROKU + path, body, {"User-Agent": AGENT, "Accept": "application/json", **head}), timeout=TIMEOUT) as a:
                    return json.loads(a.read())
            play = go(part(data[0]["id"])[len(ROKU):])["viewOptions"][0]["playId"]
            c = go("/api/v1/csrf")
            j = go("/api/v3/playback", json.dumps({"rokuId": data[0]["id"], "playId": play, "mediaFormat": "m3u", "drmType": "widevine", "quality": "hd", "providerId": "rokuavod"}).encode(), {"Content-Type": "application/json", "csrf-token": c.get("csrf") or c.get("csfr") or ""})
            s.say("a stream for a visitor: " + ("yes" if j.get("url") and not j.get("drm") else "no"))
        except (OSError, http.client.HTTPException, *BAD_SHAPE) as e:
            s.say(f"a stream for a visitor: {type(e).__name__} {e}"[:120])
    return {"r": {"data": data}, "rx": no}


ADDRESSES = {}   # of the channels in channels.json: extra.json


def extra(s, old):
    """The channels of channels.json. That list was made by hand: free, no lock, breaks that are marked, and nobody else here has them. Public lists on GitHub
    say where they are today and what is on. A channel that isn't in those lists any more is left out until it comes back."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "channels.json"), encoding="utf-8") as f:
        wanted = json.load(f)
    one = LISTS + "/BuddyChewChew/localnow-playlist-generator/main/"
    where, last = {}, ""
    for line in s.get(one + "localnow.m3u", plain=True).splitlines():
        i = re.search(r"[?&]ads\.playbackid=([0-9A-Fa-f-]{36})", line)
        if line.startswith("https://") and i:
            q = urllib.parse.urlsplit(line.strip())
            pairs = dict(urllib.parse.parse_qsl(q.query, keep_blank_values=True))     # ads.n5=ip & ads.v5=1.2.3.4: what is empty, and whose address the list was made from, stays out
            for k in [k for k in pairs if re.fullmatch(r"ads\.n[0-9]+", k)]:
                v = k.replace("ads.n", "ads.v")
                if not pairs.get(v) or pairs[k] == "ip":
                    pairs.pop(k), pairs.pop(v, None)
            where.setdefault(i[1].upper(), urllib.parse.urlunsplit(q._replace(query=urllib.parse.urlencode(pairs, quote_via=urllib.parse.quote))))
        elif line.startswith("#EXTINF"):
            i = re.search(r'tvg-id="LN_([^"]+)"', line)
            last = i[1].upper() if i else ""
        elif line.startswith("https://") and last:
            where.setdefault(last, line.strip().split("?")[0])
    some(where)
    plan = {}
    try:   # a list with addresses and times in one, packed
        t = s.get(LG + "/api/v1.0/schedulelist", {"x-device-country": "US", "x-device-language": "en"}, plain=True).strip().strip('"')
        for g in (json.loads(t) if t[:1] in "{[" else json.loads(zlib.decompress(base64.b64decode(t))))["categories"]:
            for c in g.get("channels") or []:
                if (c.get("mediaStaticUrl") or "").startswith("https://"):
                    plan[c["channelId"]] = c
    except (Fail, zlib.error, *BAD_SHAPE) as e:
        s.say(f"no answer from the third list ({type(e).__name__}: {e})"[:160])
        try:   # then the addresses of the last run
            had = s.get(urllib.parse.urljoin(OLD, "extra.json")) if OLD else {}
        except Fail:
            had = {}
        for c in wanted:
            if c.get("g") and had.get(c["id"]):
                plan[c["g"]] = {"mediaStaticUrl": had[c["id"]]}
                s.missing.add("s:" + c["id"])
    data, by = [], {}
    for c in wanted:
        u = c.get("u") or (re.sub(r"=\[[A-Z_]+\]", "=", plan[c["g"]]["mediaStaticUrl"]) if c.get("g") in plan else where.get((c.get("l") or "").upper()))
        if not u:
            continue
        ADDRESSES[c["id"]] = u
        data.append({"id": c["id"], "name": c["n"], "k": c["k"], **({"x": c["x"]} if c.get("x") else {}), **({"h": 1} if c.get("h") else {})})
        by[c.get("l") or c.get("e") or ""] = c["id"]
        for p in (plan.get(c.get("g")) or {}).get("programs") or []:
            try:
                a, b = (datetime.strptime(p[k], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() for k in ("startDateTime", "endDateTime"))
                s.add(c["id"], a, b, p.get("programTitle"), "", p.get("description"))
            except BAD_SHAPE:
                pass
    try:
        for p in ElementTree.fromstring(s.get(one + "epg.xml", plain=True).encode()).iter("programme"):
            i = by.get(p.get("channel", "")[3:])
            if i:
                a, b = (datetime.strptime(p.get(k), "%Y%m%d%H%M%S %z").timestamp() for k in ("start", "stop"))
                s.add(i, a, b, p.findtext("title"), p.findtext("sub-title"), p.findtext("desc"))
    except (Fail, ElementTree.ParseError, *BAD_SHAPE) as e:
        s.say(f"no schedule of the first list ({type(e).__name__}: {e})"[:160])
        s.missing.update("s:" + c["id"] for c in wanted if c.get("l"))
    try:
        for i, c in s.get(LISTS + "/matthuisman/i.mjh.nz/master/SamsungTVPlus/.channels.json.gz")["regions"]["us"]["channels"].items():
            if i in by:
                l = c.get("programs") or []
                for (a, title), b in zip(l, [q[0] for q in l[1:]] + [l[-1][0] + 7200 if l else 0]):
                    s.add(by[i], a, min(b, a + 86400), title, "", "")
    except (Fail, *BAD_SHAPE) as e:
        s.say(f"no schedule of the second list ({type(e).__name__}: {e})"[:160])
        s.missing.update("s:" + c["id"] for c in wanted if c.get("u"))
    return {"s": {"data": some(data)}}


# ---- Together ----

def old_file(name):
    """The guide of the last run: {} when there is none yet, None when it can't be told."""
    if not OLD:
        return {}
    s = Service("", "Last guide")
    try:
        j = s.get(urllib.parse.urljoin(OLD, name) if name else OLD)
        return j if isinstance(j, dict) else None
    except Fail as e:
        s.say(str(e))
        return {} if e.code == 404 else None


def keep_old(rows, texts, old, notes, wanted):
    """Puts the old shows that aren't over where this run has nothing."""
    n = 0
    for key, l in (old.get("shows") or {}).items():
        if not wanted(key):
            continue
        new, said = rows.setdefault(key, {}), dict((notes.get("d") or {}).get(key) or [])
        taken = [(r[0], r[0] + r[1]) for r in new.values()]
        for r in l:
            if r[0] + r[1] > FROM and r[0] < TO and not any(r[0] < b and r[0] + r[1] > a for a, b in taken):
                new[r[0]] = r
                n += r[0] + r[1] > NOW // 60
                if r[0] in said:
                    texts.setdefault(key, {})[r[0]] = said[r[0]]
    return n


def main(folder):
    began = time.time()
    was = old_file("")
    old = was or {}
    notes = old_file("details.json") or {} if old else {}
    kinds = [(Service("p", "Pluto"), pluto, "p", "pc"), (Service("x", "Plex"), plex, "x", "xc"), (Service("t", "Tubi"), tubi, "t"), (Service("m", "Xumo"), xumo), (Service("r", "Roku"), roku, "r", "rx"), (Service("s", "Extra"), extra, "s")]

    def run(k):
        s, ask = k[:2]
        try:
            part = ask(s, old)
            return part, "" if s.rows else "no shows"
        except Fail as e:
            return {}, str(e)
        except BAD_SHAPE as e:
            t = e.__traceback__
            while t.tb_next:
                t = t.tb_next
            return {}, f"unexpected answer ({type(e).__name__}: {e}, line {t.tb_lineno})"[:200]
    with ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(run, kinds))
    if all(error for _, error in answers):
        for (s, *_), (_, error) in zip(kinds, answers):
            s.say("FAILED, " + error)
        print("Nothing published: no service answered")
        return 1

    guide = {"v": 1, "at": NOW * 1000, "to": TO * 60000, "p": {"data": []}, "pc": {"data": []}, "x": {"MediaContainer": {"Channel": []}}, "xc": [], "t": {"data": []}, "r": {"data": []}, "rx": {}, "s": {"data": []}}
    rows, texts = {}, {}
    for (s, _, *names), (part, error) in zip(kinds, answers):
        if error:
            if was is None and s.key in "pxtrs":
                s.say(f"FAILED, {error}")
                print("Nothing published: the last guide can't be read, so its channels would be lost")
                return 1
            s.rows, s.texts = {}, {}
            left = keep_old(s.rows, s.texts, old, notes, lambda k: k.startswith(s.key + ":"))
            # the channels stay even when their old shows are over: those lists must never go empty
            if names and old.get(names[0]) and (left or s.key in "pxtrs"):
                part = {n: old[n] for n in names if n in old}
            s.say(f"FAILED, {error}; " + (f"the old part stays, {left} shows aren't over" if left else "no old shows left to keep"))
        elif s.missing:
            left = keep_old(s.rows, s.texts, old, notes, lambda k: k in s.missing or "m:" in s.missing and k.startswith("m:"))
            s.say(f"{left} old shows fill the gaps")
        guide.update(part)
        rows.update(s.rows)
        texts.update(s.texts)
    guide["shows"] = {k: [r for _, r in sorted(l.items())] for k, l in rows.items() if l}
    details = {"at": guide["at"], "d": {k: [[a, t] for a, t in sorted(l.items())] for k, l in texts.items() if l}}

    lists = {"p": guide["p"]["data"], "x": guide["x"]["MediaContainer"]["Channel"], "t": [c for c in guide["t"]["data"] if c["on"]], "r": guide["r"]["data"], "s": guide["s"]["data"]}
    for s, *_ in kinds:
        mine = [l for k, l in guide["shows"].items() if k.startswith(s.key + ":")]
        s.say(f"{len(lists.get(s.key, mine))} channels, {sum(map(len, mine))} shows, {s.requests} requests")
    guide["notes"] = NOTES
    os.makedirs(folder, exist_ok=True)
    ready = [(os.path.join(folder, n), json.dumps(j, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")) for n, j in (("guide.json", guide), ("details.json", details), ("extra.json", ADDRESSES or old_file("extra.json") or {}))]
    for path, body in ready:
        with open(path + ".part", "wb") as f:
            f.write(body)
    for path, body in ready:
        os.replace(path + ".part", path)
        print(f"{os.path.basename(path)}: {len(body):,} bytes, {len(gzip.compress(body, 6)):,} gzipped")
    print(f"{time.time() - began:.0f} seconds, {sum(k[0].requests for k in kinds)} requests")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("python build.py <output folder>")
    sys.exit(main(sys.argv[1]))
