package com.landesk.remote;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.util.List;

public class UpdateCheckerTest {
    @Test
    public void numericVersionComparison() {
        assertTrue(UpdateChecker.compareVersion("2.10.0", "2.9.9") > 0);
        assertTrue(UpdateChecker.compareVersion("2.5.2-lan", "v2.5.1") > 0);
        assertEquals(0, UpdateChecker.compareVersion("v2.5.1", "2.5.1"));
    }

    @Test
    public void publicChannelIgnoresLan() throws Exception {
        String json = "[{\"tag_name\":\"v2.5.2-lan\",\"assets\":[]},{\"tag_name\":\"v2.10.0\",\"body\":\"notes\",\"assets\":[{\"name\":\"LanDesk-Android.apk\",\"browser_download_url\":\"https://github.com/dreamrooe/landesk/releases/download/v2.10.0/LanDesk-Android.apk\"}]},{\"tag_name\":\"v2.9.9\",\"assets\":[]}]";
        List<UpdateChecker.UpdateInfo> releases = UpdateChecker.parseReleases(json, "public");
        assertEquals(2, releases.size());
        UpdateChecker.UpdateInfo latest = UpdateChecker.selectLatest(releases, "2.5.1");
        assertNotNull(latest);
        assertEquals("2.10.0", latest.version);
        assertEquals("https://github.com/dreamrooe/landesk/releases/download/v2.10.0/LanDesk-Android.apk", latest.androidUrl);
    }

    @Test
    public void lanChannelOnlySeesLanTags() throws Exception {
        String json = "[{\"tag_name\":\"v2.5.2\",\"assets\":[]},{\"tag_name\":\"v2.5.2-lan\",\"assets\":[]},{\"tag_name\":\"v2.9.9-lan\",\"assets\":[]}]";
        List<UpdateChecker.UpdateInfo> releases = UpdateChecker.parseReleases(json, "lan");
        assertEquals(2, releases.size());
        assertEquals("2.9.9", UpdateChecker.selectLatest(releases, "2.5.1").version);
        assertNull(UpdateChecker.selectLatest(releases, "2.9.9"));
    }

    @Test
    public void atomFallbackParsesEntry() {
        String atom = "<?xml version=\"1.0\"?><feed xmlns=\"http://www.w3.org/2005/Atom\"><entry><id>tag:github.com,2008:Repository/1/v2.5.2-lan</id><link rel=\"alternate\" href=\"https://github.com/dreamrooe/landesk/releases/tag/v2.5.2-lan\"/><content>LAN notes</content></entry></feed>";
        List<UpdateChecker.UpdateInfo> releases = UpdateChecker.parseAtom(atom, "lan");
        assertEquals(1, releases.size());
        assertEquals("v2.5.2-lan", releases.get(0).tag);
        assertEquals("2.5.2", releases.get(0).version);
    }
}
